from __future__ import annotations
import asyncio, base64, hashlib, hmac, json, os, random, re, secrets, uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Annotated
import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.database import async_session_factory, get_db
from app.dependencies import get_current_user
from app.models import ApiKey, Card, CreditTransaction, DailyDraw, DayCard as DayCardRow, Event, GuestTry, Reading as ReadingRow, User

ROOT=Path(__file__).parents[1]; DATA=Path(os.getenv("DATA_DIR","/data")); (DATA/"daycards").mkdir(parents=True,exist_ok=True)
CARDS=json.loads((ROOT/"data/cards.json").read_text()); BY_SLUG={c["slug"]:c for c in CARDS}; SECRET=os.getenv("DRAW_SECRET","dev")
BASE=os.getenv("SUB2API_BASE_URL",os.getenv("SUB2API_BASE","https://sub2api.chengying-she.top/v1")); AI_KEY=os.getenv("SUB2API_KEY","")
router=APIRouter(prefix="/api",tags=["tarot"])
CRISIS=re.compile(r"(自杀|自残|不想活|结束生命|kill myself|suicid|self[- ]?harm)",re.I)

def pub(c,detail=False):
 d={k:c.get(k) for k in ("slug","name_en","name_zh","arcana","suit","keywords_en","keywords_zh")};d["image_url"]=f"/assets/cards/{c['slug']}.webp"
 if detail:d.update({k:c.get(k) for k in ("upright_en","upright_zh","reversed_en","reversed_zh","reflection_en","reflection_zh")})
 return d
def picks(seed,day,n=1):
 raw=hmac.new(SECRET.encode(),f"{seed}:{day}:{n}".encode(),hashlib.sha256).digest();r=random.Random(int.from_bytes(raw,"big"));return [{"card":pub(c,True),"reversed":False if n==1 else r.random()<.25} for c in r.sample(CARDS,n)]
def static_read(ps,lang):
 zh=lang.startswith("zh"); chunks=[]
 for p in ps:
  c=BY_SLUG[p["card"]["slug"]]; chunks.append(c["reversed_zh" if zh and p["reversed"] else "upright_zh" if zh else "reversed_en" if p["reversed"] else "upright_en"])
 return ("## 牌面讯息\n"+"\n\n".join(chunks)+"\n\n## 与你的问题\n把牌面当作反思入口，而不是确定答案。\n\n## 今日小行动\n写下一件今天能完成的小事。\n\n## 反思问题\n此刻什么最值得你温柔地关注？" if zh else "## Card message\n"+"\n\n".join(chunks)+"\n\n## Your question\nUse the cards for reflection, not certainty.\n\n## Small action today\nWrite one manageable next step.\n\n## Reflection question\nWhat deserves your gentle attention now?")

async def auth_context(request:Request,db:AsyncSession):
 auth=request.headers.get("authorization",""); source="web"
 if not auth.lower().startswith("bearer "):return None,source
 token=auth[7:].strip()
 if token.startswith("tarot_"):
  row=(await db.execute(select(ApiKey).where(ApiKey.key_hash==hashlib.sha256(token.encode()).hexdigest(),ApiKey.revoked.is_(False)))).scalar_one_or_none()
  if not row:raise HTTPException(401,"invalid api key")
  row.last_used_at=datetime.now(timezone.utc); user=await db.get(User,row.user_id); source="web" if request.headers.get("x-tarot-source")=="web" else "mcp"
 else:
  from jose import jwt
  try:
   payload=jwt.decode(token,settings.JWT_SECRET_KEY,algorithms=[settings.JWT_ALGORITHM]); user=await db.get(User,uuid.UUID(payload["sub"])) if payload.get("type")=="access" else None
  except Exception:user=None
  if not user:raise HTTPException(401,"invalid token")
 if not user.is_active:raise HTTPException(403,"account disabled")
 return user,source

async def charge(db,user,device,cost,kind):
 if user:
  if not settings.CREDITS_ENABLED:return ("free",user.id,0)
  row=(await db.execute(select(User).where(User.id==user.id).with_for_update())).scalar_one()
  if row.credits<cost:raise HTTPException(402,"insufficient_credits")
  row.credits-=cost;db.add(CreditTransaction(user_id=row.id,amount=-cost,balance_after=row.credits,kind=kind));return ("user",row.id,cost)
 row=(await db.execute(select(GuestTry).where(GuestTry.device_id==device).with_for_update())).scalar_one_or_none()
 if not row:row=GuestTry(device_id=device,tries=0);db.add(row);await db.flush()
 if row.tries>=settings.GUEST_FREE_TRIES:raise HTTPException(429,"guest_free_tries_exhausted")
 row.tries+=1;return ("guest",device,row.tries)
async def refund(db,receipt):
 if not receipt or receipt[0]=="free" or (receipt[0]=="user" and not settings.CREDITS_ENABLED):return
 if receipt[0]=="user":
  u=(await db.execute(select(User).where(User.id==receipt[1]).with_for_update())).scalar_one();u.credits+=receipt[2];db.add(CreditTransaction(user_id=u.id,amount=receipt[2],balance_after=u.credits,kind="refund"))
 else:
  g=await db.get(GuestTry,receipt[1]);g.tries=max(0,g.tries-1)

class DailyIn(BaseModel):device_id:str=Field(min_length=4,max_length=128);local_date:date;tz:str="UTC";lang:str="en"
class ReadingIn(BaseModel):type:str;device_id:str;local_date:date;question:str|None=None;lang:str="en";history:list[dict]=[]
class DayIn(BaseModel):summary:str;local_date:date;lang:str="en";device_id:str

@router.get("/health")
async def health():return {"status":"ok"}
@router.get("/cards")
async def cards():return [pub(c) for c in CARDS]
@router.get("/cards/{slug}")
async def card(slug:str):
 if slug not in BY_SLUG:raise HTTPException(404,"card not found")
 return pub(BY_SLUG[slug],True)
@router.post("/daily")
async def daily(x:DailyIn,request:Request,db:Annotated[AsyncSession,Depends(get_db)]):
 user,source=await auth_context(request,db); seed=str(user.id) if user else x.device_id
 q=select(DailyDraw).where(DailyDraw.local_date==x.local_date,DailyDraw.user_id==user.id) if user else select(DailyDraw).where(DailyDraw.local_date==x.local_date,DailyDraw.device_id==x.device_id,DailyDraw.user_id.is_(None))
 row=(await db.execute(q)).scalar_one_or_none()
 if not row:
  p=picks(seed,str(x.local_date))[0];row=DailyDraw(user_id=user.id if user else None,device_id=None if user else x.device_id,local_date=x.local_date,card_slug=p["card"]["slug"],source=source);db.add(row);await db.flush()
 return {"card":pub(BY_SLUG[row.card_slug],True),"local_date":str(x.local_date)}
@router.post("/reading/stream")
async def reading(x:ReadingIn,request:Request,db:Annotated[AsyncSession,Depends(get_db)]):
 user,source=await auth_context(request,db)
 if x.type not in ("daily","spread"):raise HTTPException(400,"type must be daily or spread")
 receipt=await charge(db,user,x.device_id,settings.CREDITS_PER_SPREAD,"spread") if x.type=="spread" else None
 seed=str(user.id) if user else x.device_id; ps=picks(seed,str(x.local_date)+(x.question or ""),3 if x.type=="spread" else 1)
 async def gen():
  yield "data: "+json.dumps({"cards":[dict(p["card"],reversed=p["reversed"]) for p in ps]},ensure_ascii=False)+"\n\n"
  content=static_read(ps,x.lang) if not CRISIS.search(x.question or "") else ("请立即联系可信任的人或当地紧急服务。" if x.lang.startswith("zh") else "Please contact someone you trust or local emergency services now.")
  try:
   async with async_session_factory() as s:
    s.add(ReadingRow(user_id=user.id if user else None,device_id=None if user else x.device_id,type=x.type,cards=[dict(p["card"],reversed=p["reversed"]) for p in ps],question=(x.question or "")[:500],content=content,source=source));await s.commit()
   yield "data: "+json.dumps({"content":content},ensure_ascii=False)+"\n\n";yield "data: [DONE]\n\n"
  except Exception:
   if receipt:
    async with async_session_factory() as s:await refund(s,receipt);await s.commit()
   yield "data: "+json.dumps({"error":"generation failed"})+"\n\n"
 return StreamingResponse(gen(),media_type="text/event-stream",headers={"X-Credits-Remaining":str(user.credits if user else max(0,settings.GUEST_FREE_TRIES-(receipt and receipt[2] or 0)))})

async def run_job(jid,summary,lang):
 async with async_session_factory() as db:
  row=await db.get(DayCardRow,jid)
  try:
   arch=picks(row.summary_hash,"daycard")[0]["card"]; c=BY_SLUG[arch["slug"]]; out=DATA/"daycards"/f"{jid}.png"
   # Produce a valid local image even when the optional AI image provider is unavailable.
   from PIL import Image,ImageDraw
   im=Image.new("RGB",(768,1152),(7,12,32));d=ImageDraw.Draw(im);d.rectangle((35,35,733,1117),outline=(217,181,93),width=5);d.ellipse((180,230,588,638),outline=(217,181,93),width=4);d.text((90,950),c["name_en"],fill=(244,220,156));im.save(out)
   row.card_name_en=c["name_en"];row.card_name_zh=c["name_zh"];row.epithet_en="A mirror for the day";row.epithet_zh="今日之镜";row.archetype_slug=c["slug"];row.image_path=f"/assets/daycards/{jid}.png";row.reading=c["upright_zh" if lang.startswith("zh") else "upright_en"];row.reflection=c["reflection_zh" if lang.startswith("zh") else "reflection_en"];row.status="done";row.finished_at=datetime.now(timezone.utc)
  except Exception as e:
   row.status="failed";row.error=str(e)[:400];row.finished_at=datetime.now(timezone.utc)
   if row.user_id and row.charged:await refund(db,("user",row.user_id,settings.CREDITS_PER_DAY_CARD))
   elif not row.user_id:await refund(db,("guest",row.device_id,1))
  await db.commit()
@router.post("/day-card")
async def day_card(x:DayIn,request:Request,bg:BackgroundTasks,db:Annotated[AsyncSession,Depends(get_db)]):
 if not x.summary.strip() or len(x.summary)>2000:raise HTTPException(400,"summary is required and must be at most 2000 characters")
 user,source=await auth_context(request,db);receipt=await charge(db,user,x.device_id,settings.CREDITS_PER_DAY_CARD,"day_card")
 row=DayCardRow(user_id=user.id if user else None,device_id=None if user else x.device_id,local_date=x.local_date,summary_hash=hashlib.sha256(x.summary.strip().encode()).hexdigest(),lang=x.lang,status="pending",source=source,charged=not user or settings.CREDITS_ENABLED);db.add(row);await db.flush();bg.add_task(run_job,row.id,x.summary.strip(),x.lang)
 return {"job_id":str(row.id),"credits":user.credits if user else None,"guest_tries_remaining":None if user else settings.GUEST_FREE_TRIES-receipt[2],"credits_enabled":settings.CREDITS_ENABLED}
@router.get("/day-card/{jid}")
async def day_job(jid:uuid.UUID,db:Annotated[AsyncSession,Depends(get_db)]):
 r=await db.get(DayCardRow,jid)
 if not r:raise HTTPException(404,"job not found")
 return {"status":r.status,"card_name_en":r.card_name_en,"card_name_zh":r.card_name_zh,"epithet_en":r.epithet_en,"epithet_zh":r.epithet_zh,"archetype_slug":r.archetype_slug,"image_url":r.image_path,"reading":r.reading,"reflection_question":r.reflection,"error":r.error}

@router.get("/me/collection")
async def collection(request:Request,db:Annotated[AsyncSession,Depends(get_db)],limit:int=50,source:str|None=None):
 user,_=await auth_context(request,db)
 if not user:raise HTTPException(401,"authentication required")
 filt=lambda cls:[cls.user_id==user.id]+([cls.source==source] if source else [])
 ds=(await db.execute(select(DailyDraw).where(*filt(DailyDraw)).order_by(DailyDraw.created_at.desc()).limit(limit))).scalars().all();rs=(await db.execute(select(ReadingRow).where(*filt(ReadingRow)).order_by(ReadingRow.created_at.desc()).limit(limit))).scalars().all();js=(await db.execute(select(DayCardRow).where(*filt(DayCardRow),DayCardRow.status=="done").order_by(DayCardRow.created_at.desc()).limit(limit))).scalars().all()
 items=[]
 for x in ds:
  c=BY_SLUG[x.card_slug];items.append({"kind":"daily","id":str(x.id),"title_en":c["name_en"],"title_zh":c["name_zh"],"image_url":f"/assets/cards/{x.card_slug}.webp","summary":c["upright_en"][:180],"source":x.source,"created_at":x.created_at.isoformat()})
 for x in rs:
  c=x.cards[0] if x.cards else {};items.append({"kind":"reading","id":str(x.id),"title_en":"Three-card reflection" if x.type=="spread" else "Daily reflection","title_zh":"三牌解读" if x.type=="spread" else "每日解读","image_url":c.get("image_url"),"summary":x.content[:180],"source":x.source,"created_at":x.created_at.isoformat()})
 for x in js:items.append({"kind":"day-card","id":str(x.id),"title_en":x.card_name_en,"title_zh":x.card_name_zh,"image_url":x.image_path,"summary":(x.reading or "")[:180],"source":x.source,"created_at":x.created_at.isoformat()})
 items.sort(key=lambda i:i["created_at"],reverse=True);return {"items":items[:limit]}
@router.get("/me/collection/{kind}/{item_id}")
async def collection_detail(kind:str,item_id:uuid.UUID,request:Request,db:Annotated[AsyncSession,Depends(get_db)]):
 user,_=await auth_context(request,db); cls={"daily":DailyDraw,"reading":ReadingRow,"day-card":DayCardRow}.get(kind)
 if not user or not cls:raise HTTPException(404,"not found")
 x=(await db.execute(select(cls).where(cls.id==item_id,cls.user_id==user.id))).scalar_one_or_none()
 if not x:raise HTTPException(404,"not found")
 if kind=="daily":return {"kind":kind,"card":pub(BY_SLUG[x.card_slug],True),"source":x.source,"created_at":x.created_at}
 if kind=="reading":return {"kind":kind,"cards":x.cards,"question":x.question,"content":x.content,"source":x.source,"created_at":x.created_at}
 return {"kind":kind,"card_name_en":x.card_name_en,"card_name_zh":x.card_name_zh,"image_url":x.image_path,"reading":x.reading,"reflection":x.reflection,"source":x.source,"created_at":x.created_at}
class KeyIn(BaseModel):name:str=Field(min_length=1,max_length=100)
@router.post("/me/api-keys")
async def create_key(body:KeyIn,user:Annotated[User,Depends(get_current_user)],db:Annotated[AsyncSession,Depends(get_db)]):
 raw="tarot_"+secrets.token_urlsafe(32);row=ApiKey(user_id=user.id,key_hash=hashlib.sha256(raw.encode()).hexdigest(),key_prefix=raw[:12],name=body.name);db.add(row);await db.flush();return {"id":str(row.id),"name":row.name,"api_key":raw,"created_at":row.created_at}
@router.get("/me/api-keys")
async def list_keys(user:Annotated[User,Depends(get_current_user)],db:Annotated[AsyncSession,Depends(get_db)]):
 rows=(await db.execute(select(ApiKey).where(ApiKey.user_id==user.id).order_by(ApiKey.created_at.desc()))).scalars().all();return [{"id":str(x.id),"name":x.name,"key_prefix":x.key_prefix+"…","created_at":x.created_at,"last_used_at":x.last_used_at,"revoked":x.revoked} for x in rows]
@router.delete("/me/api-keys/{kid}")
async def revoke_key(kid:uuid.UUID,user:Annotated[User,Depends(get_current_user)],db:Annotated[AsyncSession,Depends(get_db)]):
 x=(await db.execute(select(ApiKey).where(ApiKey.id==kid,ApiKey.user_id==user.id))).scalar_one_or_none()
 if not x:raise HTTPException(404,"key not found")
 x.revoked=True;return {"ok":True}
@router.get("/mcp/whoami")
async def whoami(request:Request,db:Annotated[AsyncSession,Depends(get_db)]):
 user,source=await auth_context(request,db)
 if not user or source!="mcp":raise HTTPException(401,"valid API key required")
 return {"email":user.email,"credits":user.credits,"credits_enabled":settings.CREDITS_ENABLED}

@router.get("/admin/content")
async def admin_content(admin:Annotated[User,Depends(get_current_user)],db:Annotated[AsyncSession,Depends(get_db)]):
 if admin.role!="admin":raise HTTPException(403,"admin required")
 days=(await db.execute(select(DayCardRow).order_by(DayCardRow.created_at.desc()).limit(100))).scalars().all();reads=(await db.execute(select(ReadingRow).order_by(ReadingRow.created_at.desc()).limit(100))).scalars().all();return {"day_cards":[{"id":str(x.id),"name":x.card_name_en,"source":x.source,"status":x.status,"created_at":x.created_at} for x in days],"readings":[{"id":str(x.id),"type":x.type,"source":x.source,"content":x.content[:200],"created_at":x.created_at} for x in reads]}
@router.delete("/admin/content/{kind}/{item_id}")
async def del_content(kind:str,item_id:uuid.UUID,admin:Annotated[User,Depends(get_current_user)],db:Annotated[AsyncSession,Depends(get_db)]):
 if admin.role!="admin":raise HTTPException(403,"admin required")
 cls=DayCardRow if kind=="day-card" else ReadingRow if kind=="reading" else None
 if not cls:raise HTTPException(404,"not found")
 await db.execute(delete(cls).where(cls.id==item_id));return {"ok":True}
