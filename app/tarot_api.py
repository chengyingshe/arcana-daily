from __future__ import annotations
import asyncio, base64, hashlib, hmac, io, json, logging, os, random, re, secrets, uuid
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Annotated, AsyncIterator
import httpx
from PIL import Image
from redis.asyncio import Redis
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.database import async_session_factory, get_db
from app.dependencies import get_current_user
from app.i18n import CRISIS_TEXT, DAY_HEADINGS, LANGUAGE_NAMES, READING_HEADINGS, SUPPORTED_LANGS, normalize_lang
from app.models import ApiKey, Card, CreditTransaction, DailyDraw, DayCard as DayCardRow, Event, GuestTry, Reading as ReadingRow, User

ROOT=Path(__file__).parents[1]; DATA=Path(os.getenv("DATA_DIR","/data")); (DATA/"daycards").mkdir(parents=True,exist_ok=True)
CARDS=json.loads((ROOT/"data/cards.json").read_text()); BY_SLUG={c["slug"]:c for c in CARDS}; SECRET=os.getenv("DRAW_SECRET","dev")
BASE=os.getenv("SUB2API_BASE_URL",os.getenv("SUB2API_BASE","https://sub2api.chengying-she.top/v1")).rstrip("/"); AI_KEY=os.getenv("SUB2API_KEY","")
CHAT_MODEL="gpt-5.6-sol"; IMAGE_MODEL="gpt-image-2"
STYLE_SUFFIX="Modern flat illustration style, deep navy blue night background with subtle stars, elegant gold line accents and a thin gold border frame, single central scene, vertical composition, no text, no letters, no numbers, no watermark"
log=logging.getLogger(__name__)
router=APIRouter(prefix="/api",tags=["tarot"])
CRISIS=re.compile(r"(自杀|自殺|自残|自傷|不想活|结束生命|死にたい|자살|자해|죽고 싶|kill myself|suicid|self[- ]?harm|matarme|suicidarme|autolesi|me tuer|Selbstmord|Suizid|mich töten|Selbstverletz)",re.I)

def pub(c,detail=False):
 localized=tuple(f"{field}_{lang}" for lang in SUPPORTED_LANGS for field in ("name","keywords"))
 d={k:c.get(k) for k in ("slug","arcana","suit",*localized)};d["image_url"]=f"/assets/cards/{c['slug']}.webp"
 if detail:
  detail_fields=tuple(f"{field}_{lang}" for lang in SUPPORTED_LANGS for field in ("upright","reversed","reflection"))
  d.update({k:c.get(k) for k in detail_fields})
 return d
def picks(seed,day,n=1):
 raw=hmac.new(SECRET.encode(),f"{seed}:{day}:{n}".encode(),hashlib.sha256).digest();r=random.Random(int.from_bytes(raw,"big"));return [{"card":pub(c,True),"reversed":False if n==1 else r.random()<.25} for c in r.sample(CARDS,n)]
def static_read(ps,lang):
 lang=normalize_lang(lang); chunks=[]
 fallback={"zh": ("把牌面当作反思入口，而不是确定答案。","写下一件今天能完成的小事。","此刻什么最值得你温柔地关注？"),
 "en": ("Use the cards for reflection, not certainty.","Write one manageable next step.","What deserves your gentle attention now?"),
 "ja": ("カードを確実な答えではなく、振り返りの入口として受け取ってください。","今日できる小さな一歩を書き出しましょう。","今、やさしく目を向けたいことは何ですか？"),
 "ko": ("카드를 확정적인 답이 아닌 성찰의 출발점으로 바라보세요.","오늘 할 수 있는 작은 한 가지를 적어 보세요.","지금 무엇에 다정한 관심을 기울이고 싶나요?"),
 "es": ("Usa las cartas como punto de partida para reflexionar, no como certeza.","Anota un pequeño paso que puedas dar hoy.","¿Qué merece ahora tu atención amable?"),
 "fr": ("Considérez les cartes comme une invitation à réfléchir, non comme une certitude.","Notez un petit pas réalisable aujourd’hui.","Qu’est-ce qui mérite maintenant votre attention bienveillante ?"),
 "de": ("Nutze die Karten als Anstoß zur Reflexion, nicht als Gewissheit.","Notiere einen kleinen, heute machbaren Schritt.","Was verdient jetzt deine freundliche Aufmerksamkeit?")}[lang]
 for p in ps:
  c=BY_SLUG[p["card"]["slug"]]; key=f"{'reversed' if p['reversed'] else 'upright'}_{lang}";chunks.append(c.get(key) or c[f"{'reversed' if p['reversed'] else 'upright'}_en"])
 h=READING_HEADINGS[lang]
 return f"## {h[0]}\n"+"\n\n".join(chunks)+f"\n\n## {h[1]}\n{fallback[0]}\n\n## {h[2]}\n{fallback[1]}\n\n## {h[3]}\n{fallback[2]}"

def _ai_headers():
 if not AI_KEY:raise RuntimeError("SUB2API_KEY is not configured")
 return {"Authorization":f"Bearer {AI_KEY}","Content-Type":"application/json"}

def _json_object(text):
 text=text.strip(); text=re.sub(r"^```(?:json)?\s*|\s*```$","",text,flags=re.I)
 start=text.find("{");end=text.rfind("}")
 if start<0 or end<start:raise ValueError("AI response did not contain a JSON object")
 return json.loads(text[start:end+1])

async def _chat(messages,*,json_mode=False):
 payload={"model":CHAT_MODEL,"messages":messages,"stream":False}
 if json_mode:payload["response_format"]={"type":"json_object"}
 async with httpx.AsyncClient(timeout=180) as client:
  r=await client.post(f"{BASE}/chat/completions",headers=_ai_headers(),json=payload);r.raise_for_status()
  return r.json()["choices"][0]["message"]["content"]

async def _day_concept(summary,lang):
 lang=normalize_lang(lang);slugs=", ".join(BY_SLUG)
 prompt=f'''Create a one-of-a-kind personal tarot card inspired by this factual day summary: {summary!r}.
Return JSON only with exactly these fields: themes (array), mood, archetype_slug, card_name_en, card_name_zh, name_local, epithet_en, epithet_zh, symbols (array), image_prompt. name_local must be the card name in {LANGUAGE_NAMES[lang]} (it may equal card_name_zh or card_name_en for those request languages).
Choose archetype_slug from this exact list: {slugs}. card_name_en and card_name_zh must be newly coined names for this day and must NOT equal the selected archetype's standard English or Chinese name. symbols must be concrete real elements from the summary. image_prompt must be English, visually describe those symbols in one coherent scene, and contain no text to render.'''
 last=None
 for attempt in range(2):
  try:
   obj=_json_object(await _chat([{"role":"system","content":"You are a careful tarot art director. Tarot is for reflection, never prediction. Obey the JSON schema and preserve concrete details from the supplied day."},{"role":"user","content":prompt}],json_mode=True))
   required=("themes","mood","archetype_slug","card_name_en","card_name_zh","name_local","epithet_en","epithet_zh","symbols","image_prompt")
   if any(k not in obj for k in required) or obj["archetype_slug"] not in BY_SLUG:raise ValueError("invalid day-card concept schema or archetype")
   arch=BY_SLUG[obj["archetype_slug"]]
   if obj["card_name_en"].strip().casefold()==arch["name_en"].strip().casefold() or obj["card_name_zh"].strip()==arch["name_zh"].strip():raise ValueError("personal card name equals archetype name")
   if not isinstance(obj["symbols"],list) or len(obj["symbols"])<2:raise ValueError("at least two concrete symbols are required")
   return obj
  except Exception as e:last=e
 raise RuntimeError(f"concept generation failed after retry: {last}")

async def _day_image(prompt,jid):
 payload={"model":IMAGE_MODEL,"prompt":f"{prompt.rstrip('. ')}. {STYLE_SUFFIX}","size":"1024x1536","response_format":"b64_json"}
 last=None
 for attempt in range(3):
  try:
   async with httpx.AsyncClient(timeout=300) as client:
    r=await client.post(f"{BASE}/images/generations",headers=_ai_headers(),json=payload);r.raise_for_status();item=r.json()["data"][0]
    if item.get("b64_json"):raw=base64.b64decode(item["b64_json"])
    elif item.get("url"):
     async with httpx.AsyncClient(timeout=180) as client:
      image_response=await client.get(item["url"]);image_response.raise_for_status();raw=image_response.content
    else:raise ValueError("image API returned neither b64_json nor url")
    with Image.open(io.BytesIO(raw)) as im:
     im=im.convert("RGB");height=round(im.height*768/im.width);im=im.resize((768,height),Image.Resampling.LANCZOS)
     out=DATA/"daycards"/f"{jid}.webp";im.save(out,"WEBP",quality=92,method=6)
    return f"/assets/daycards/{jid}.webp"
  except Exception as e:
   last=e
   if attempt<2:await asyncio.sleep(10)
 raise RuntimeError(f"image generation failed after 3 attempts: {last}")

async def _day_reading(summary,concept,lang):
 lang=normalize_lang(lang);language=LANGUAGE_NAMES[lang];headings=" / ".join(DAY_HEADINGS[lang])
 prompt=f'''Respond in {language} about the unique card concept below and this day summary.
Day summary: {summary}
Concept: {json.dumps(concept,ensure_ascii=False)}
The reading must explicitly mention at least two concrete events/elements from the day summary. Use exactly these three headed sections, verbatim and in this order: {headings}. Then provide a separate reflection_question field in {language}. Never predict, promise outcomes, claim supernatural certainty, diagnose, or give medical/legal/financial advice. Return JSON only: {{"reading":"...","reflection_question":"..."}}.'''
 obj=_json_object(await _chat([{"role":"system","content":"You write grounded, warm tarot reflections. Cards are metaphors for self-reflection, not predictions or facts."},{"role":"user","content":prompt}],json_mode=True))
 if not obj.get("reading") or not obj.get("reflection_question"):raise ValueError("reading response missing fields")
 return obj

async def _stream_chat(messages)->AsyncIterator[str]:
 payload={"model":CHAT_MODEL,"messages":messages,"stream":True}
 async with httpx.AsyncClient(timeout=180) as client:
  async with client.stream("POST",f"{BASE}/chat/completions",headers=_ai_headers(),json=payload) as r:
   r.raise_for_status()
   async for line in r.aiter_lines():
    if not line.startswith("data:"):continue
    data=line[5:].strip()
    if not data or data=="[DONE]":continue
    obj=json.loads(data);choices=obj.get("choices") or []
    if not choices:continue
    delta=choices[0].get("delta",{}).get("content")
    if delta:yield delta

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

async def _fixed_window_limit(key:str,limit:int,window_seconds:int,message:str):
 try:
  redis=Redis.from_url(settings.REDIS_URL,decode_responses=True)
  try:
   count=await redis.incr(key)
   if count==1:await redis.expire(key,window_seconds)
  finally:await redis.aclose()
 except Exception:
  log.exception("rate limit backend unavailable")
  raise HTTPException(503,"rate_limit_unavailable")
 if count>limit:raise HTTPException(429,message)

async def reading_rate_limit(request:Request):
 forwarded=request.headers.get("x-forwarded-for","").split(",")[-1].strip()
 ip=forwarded or (request.client.host if request.client else "unknown")
 bucket=int(datetime.now(timezone.utc).timestamp())//settings.READING_RATE_WINDOW_SECONDS
 await _fixed_window_limit(f"tarot:reading:{ip}:{bucket}",settings.READING_RATE_LIMIT,settings.READING_RATE_WINDOW_SECONDS,"reading_rate_limit_exceeded_try_again_later")

async def day_card_daily_limit(user:User):
 # API keys use the same user id, so MCP cannot bypass the web allowance.
 # Use the server day so clients cannot evade the guardrail with local_date.
 server_day=datetime.now(timezone.utc).date().isoformat()
 key=f"tarot:day-card:{user.id}:{server_day}"
 await _fixed_window_limit(key,settings.DAY_CARD_DAILY_LIMIT,172800,"day_card_daily_limit_reached_try_again_tomorrow")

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
@router.get("/guest-status")
async def guest_status(device_id:str,db:Annotated[AsyncSession,Depends(get_db)]):
 row=(await db.execute(select(GuestTry).where(GuestTry.device_id==device_id))).scalar_one_or_none()
 used=min(row.tries if row else 0,settings.GUEST_FREE_TRIES)
 return {"remaining":max(0,settings.GUEST_FREE_TRIES-used),"limit":settings.GUEST_FREE_TRIES,"used":used}
@router.get("/cards")
async def cards():return [pub(c) for c in CARDS]
@router.get("/cards/{slug}")
async def card(slug:str):
 if slug not in BY_SLUG:raise HTTPException(404,"card not found")
 return pub(BY_SLUG[slug],True)
@router.post("/daily")
async def daily(x:DailyIn,request:Request,db:Annotated[AsyncSession,Depends(get_db)]):
 x.lang=normalize_lang(x.lang);user,source=await auth_context(request,db); seed=str(user.id) if user else x.device_id
 q=select(DailyDraw).where(DailyDraw.local_date==x.local_date,DailyDraw.user_id==user.id) if user else select(DailyDraw).where(DailyDraw.local_date==x.local_date,DailyDraw.device_id==x.device_id,DailyDraw.user_id.is_(None))
 row=(await db.execute(q)).scalar_one_or_none()
 if not row:
  p=picks(seed,str(x.local_date))[0];row=DailyDraw(user_id=user.id if user else None,device_id=None if user else x.device_id,local_date=x.local_date,card_slug=p["card"]["slug"],source=source);db.add(row);await db.flush()
 return {"card":pub(BY_SLUG[row.card_slug],True),"local_date":str(x.local_date)}
@router.post("/reading/stream")
async def reading(x:ReadingIn,request:Request,db:Annotated[AsyncSession,Depends(get_db)]):
 x.lang=normalize_lang(x.lang);await reading_rate_limit(request)
 user,source=await auth_context(request,db)
 if x.type not in ("daily","spread"):raise HTTPException(400,"type must be daily or spread")
 receipt=await charge(db,user,x.device_id,settings.CREDITS_PER_SPREAD,"spread") if x.type=="spread" else (await charge(db,None,x.device_id,0,"daily") if not user else None)
 if receipt:await db.commit()
 seed=str(user.id) if user else x.device_id; ps=picks(seed,str(x.local_date)+(x.question or ""),3 if x.type=="spread" else 1)
 cards_payload=[dict(p["card"],reversed=p["reversed"]) for p in ps]
 lang=x.lang;zh=lang=="zh";card_context=[]
 for i,p in enumerate(ps,1):
  c=BY_SLUG[p["card"]["slug"]];base="reversed" if p["reversed"] else "upright";meaning=c.get(f"{base}_{lang}") or c[f"{base}_en"]
  name=c.get(f"name_{lang}") or c["name_en"];direction="reversed" if p["reversed"] else "upright"
  card_context.append(f"{i}. {name} ({direction}): {meaning}")
 history=json.dumps(x.history[-6:],ensure_ascii=False)[:3000];headings=READING_HEADINGS[lang]
 system=(f"Respond only in {LANGUAGE_NAMES[lang]}. You are a warm, careful tarot reflection guide. Tarot is only for entertainment and self-reflection: "
         "never predict the future, assert fate, guarantee outcomes, or give medical, legal, investment, or life-and-death advice. "
         f"Use exactly four sections with these headings: ## {headings[0]}, ## {headings[1]}, ## {headings[2]}, ## {headings[3]}. "
         "Respond directly to the concrete situation while preserving the user's agency.")
 default_question="今天有什么值得留意？" if zh else "What deserves attention today?"
 prompt=f"Question: {x.question or default_question}\nSpread persona: {'past influence / present / next step' if x.type=='spread' else 'daily mirror'}\nCards and meanings:\n"+"\n".join(card_context)+f"\nPrior conversation summaries: {history or 'none'}"
 async def gen():
  yield "data: "+json.dumps({"cards":cards_payload},ensure_ascii=False)+"\n\n"
  content=""
  try:
   if CRISIS.search(x.question or ""):
    content=CRISIS_TEXT[lang]
    yield "data: "+json.dumps({"content":content},ensure_ascii=False)+"\n\n"
   else:
    try:
     async for chunk in _stream_chat([{"role":"system","content":system},{"role":"user","content":prompt}]):
      content+=chunk;yield "data: "+json.dumps({"content":chunk},ensure_ascii=False)+"\n\n"
    except Exception:
     log.exception("LLM reading stream failed; using static fallback")
     content=static_read(ps,x.lang)
     for chunk in re.findall(r".{1,80}(?:\s+|$)|\n+",content,flags=re.S):
      yield "data: "+json.dumps({"content":chunk},ensure_ascii=False)+"\n\n"
   async with async_session_factory() as s:
    s.add(ReadingRow(user_id=user.id if user else None,device_id=None if user else x.device_id,type=x.type,cards=cards_payload,question=(x.question or "")[:500],content=content,source=source));await s.commit()
   yield "data: [DONE]\n\n"
  except Exception:
   log.exception("reading generation or persistence failed")
   if receipt:
    async with async_session_factory() as s:await refund(s,receipt);await s.commit()
   yield "data: "+json.dumps({"error":"generation failed"})+"\n\n"
 return StreamingResponse(gen(),media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no","X-Credits-Remaining":str(user.credits if user else max(0,settings.GUEST_FREE_TRIES-(receipt and receipt[2] or 0)))})

async def run_job(jid,summary,lang):
 async with async_session_factory() as db:
  row=await db.get(DayCardRow,jid)
  try:
   concept=await _day_concept(summary,lang)
   image_path=await _day_image(concept["image_prompt"],jid)
   reading=await _day_reading(summary,concept,lang)
   row.card_name_en=concept["card_name_en"][:120];row.card_name_zh=concept["card_name_zh"][:120];row.name_local=concept["name_local"][:120]
   row.epithet_en=concept["epithet_en"][:200];row.epithet_zh=concept["epithet_zh"][:200]
   row.archetype_slug=concept["archetype_slug"];row.image_path=image_path
   row.reading=reading["reading"];row.reflection=reading["reflection_question"]
   row.status="done";row.error=None;row.finished_at=datetime.now(timezone.utc)
  except Exception as e:
   log.exception("day-card job %s failed",jid)
   row.status="failed";row.error=str(e)[:400];row.finished_at=datetime.now(timezone.utc)
   if row.user_id and row.charged:await refund(db,("user",row.user_id,settings.CREDITS_PER_DAY_CARD))
   elif not row.user_id:await refund(db,("guest",row.device_id,1))
  await db.commit()
@router.post("/day-card")
async def day_card(x:DayIn,request:Request,bg:BackgroundTasks,db:Annotated[AsyncSession,Depends(get_db)]):
 x.lang=normalize_lang(x.lang);summary=x.summary.strip()
 if not summary or len(x.summary)>2000:raise HTTPException(400,"summary is required and must be at most 2000 characters")
 user,source=await auth_context(request,db);summary_hash=hashlib.sha256(summary.encode()).hexdigest()
 if user:await day_card_daily_limit(user)
 receipt=await charge(db,user,x.device_id,settings.CREDITS_PER_DAY_CARD,"day_card")
 cached=(await db.execute(select(DayCardRow).where(DayCardRow.summary_hash==summary_hash,DayCardRow.lang==x.lang,DayCardRow.status=="done").order_by(DayCardRow.finished_at.desc()).limit(1))).scalar_one_or_none()
 if cached:
  await db.commit()
  return {"job_id":str(cached.id),"credits":user.credits if user else None,"guest_tries_remaining":None if user else settings.GUEST_FREE_TRIES-receipt[2],"credits_enabled":settings.CREDITS_ENABLED,"cached":True}
 row=DayCardRow(user_id=user.id if user else None,device_id=None if user else x.device_id,local_date=x.local_date,summary_hash=summary_hash,lang=x.lang,status="pending",source=source,charged=not user or settings.CREDITS_ENABLED);db.add(row);await db.flush();await db.commit();bg.add_task(run_job,row.id,summary,x.lang)
 return {"job_id":str(row.id),"credits":user.credits if user else None,"guest_tries_remaining":None if user else settings.GUEST_FREE_TRIES-receipt[2],"credits_enabled":settings.CREDITS_ENABLED,"cached":False}
@router.get("/day-card/{jid}")
async def day_job(jid:uuid.UUID,db:Annotated[AsyncSession,Depends(get_db)]):
 r=await db.get(DayCardRow,jid)
 if not r:raise HTTPException(404,"job not found")
 return {"status":r.status,"card_name_en":r.card_name_en,"card_name_zh":r.card_name_zh,"name_local":r.name_local,"lang":r.lang,"epithet_en":r.epithet_en,"epithet_zh":r.epithet_zh,"archetype_slug":r.archetype_slug,"image_url":r.image_path,"reading":r.reading,"reflection_question":r.reflection,"error":r.error}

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
 for x in js:items.append({"kind":"day-card","id":str(x.id),"title_en":x.card_name_en,"title_zh":x.card_name_zh,"title_local":x.name_local,"lang":x.lang,"image_url":x.image_path,"summary":(x.reading or "")[:180],"source":x.source,"created_at":x.created_at.isoformat()})
 items.sort(key=lambda i:i["created_at"],reverse=True);return {"items":items[:limit]}
@router.get("/me/collection/{kind}/{item_id}")
async def collection_detail(kind:str,item_id:uuid.UUID,request:Request,db:Annotated[AsyncSession,Depends(get_db)]):
 user,_=await auth_context(request,db); cls={"daily":DailyDraw,"reading":ReadingRow,"day-card":DayCardRow}.get(kind)
 if not user or not cls:raise HTTPException(404,"not found")
 x=(await db.execute(select(cls).where(cls.id==item_id,cls.user_id==user.id))).scalar_one_or_none()
 if not x:raise HTTPException(404,"not found")
 if kind=="daily":return {"kind":kind,"card":pub(BY_SLUG[x.card_slug],True),"source":x.source,"created_at":x.created_at}
 if kind=="reading":return {"kind":kind,"cards":x.cards,"question":x.question,"content":x.content,"source":x.source,"created_at":x.created_at}
 return {"kind":kind,"card_name_en":x.card_name_en,"card_name_zh":x.card_name_zh,"name_local":x.name_local,"lang":x.lang,"image_url":x.image_path,"reading":x.reading,"reflection":x.reflection,"source":x.source,"created_at":x.created_at}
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
