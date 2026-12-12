from __future__ import annotations
from app.services.analytics_service import record_event
import asyncio, base64, hashlib, hmac, io, json, logging, os, random, re, secrets, unicodedata, uuid
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from typing import Annotated, AsyncIterator
from zoneinfo import ZoneInfo
import httpx
from PIL import Image
from redis.asyncio import Redis
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from app.config import settings
from app.database import async_session_factory, get_db
from app.dependencies import get_current_user
from app.i18n import CRISIS_TEXT, DAY_HEADINGS, LANGUAGE_NAMES, READING_HEADINGS, SUPPORTED_LANGS, normalize_lang
from app.models import (ApiKey, Card, CreditTransaction, DailyDiscoveryCounter, DailyDraw,
    DayCard as DayCardRow, DiscoveredCard, Event, GuestTry, HiddenCard, LedgerEntry,
    Reading as ReadingRow, StardustLedger, User, UserCard, UserPity)
from app.services.draw_engine import (DrawContext, HMACRandom, PityState, draw as engine_draw,
    fallback_themes, genesis_probability, next_pity, odds_table, PRO_ODDS_TABLE,
    roll_genesis, roll_rarity, weighted_roll)
from app.services.billing_service import user_is_pro, reserve_generation, finish_generation
from app.services.ledger_service import append_entry, find_daily_entry
from app.services.v28_service import (award_daily_first, buy_boost, is_pro, locked_pity,
    next_sequence, record_card, shanghai_today)
from app.services.discovery_service import reserve_slot, run_discovery_job
from app.services.progression_service import achievement_status, award_achievements, leaderboard

ROOT=Path(__file__).parents[1]; DATA=Path(os.getenv("DATA_DIR","/data")); (DATA/"daycards").mkdir(parents=True,exist_ok=True)
CARDS=json.loads((ROOT/"data/cards.json").read_text()); BY_SLUG={c["slug"]:c for c in CARDS}; SECRET=os.getenv("DRAW_SECRET","dev")
BASE=os.getenv("SUB2API_BASE_URL",os.getenv("SUB2API_BASE","https://sub2api.chengying-she.top/v1")).rstrip("/"); AI_KEY=os.getenv("SUB2API_KEY","")
CHAT_MODEL="gpt-5.6-sol"; CRISIS_MODEL=os.getenv("CRISIS_MODEL",CHAT_MODEL); IMAGE_MODEL="gpt-image-2"
STYLE_SUFFIX="Modern flat illustration style, deep navy blue night background with subtle stars, elegant gold line accents and a thin gold border frame, single central scene, vertical composition, no text, no letters, no numbers, no watermark"
log=logging.getLogger(__name__)
router=APIRouter(prefix="/api",tags=["tarot"])
RANK={"common":0,"uncommon":1,"rare":2,"epic":3,"legendary":4,"hidden":5}
# High-recall local route. Keep direct and indirect expressions in all seven
# supported languages; the model route below catches semantic paraphrases.
CRISIS=re.compile(
 r"(自杀|自殺|自残|自傷|不想活|不想再活|结束生命|消失算了|活着没意思|活著沒意思|不如死了|没理由活|沒有理由活|"
 r"死にたい|生きていたくない|いない方がいい|生きる意味がない|消えてしまいたい|"
 r"자살|자해|죽고 싶|살고 싶지 않|내가 없는 게 (?:모두에게 )?나[을았]|살아갈 이유가 없|사라지고 싶|"
 r"kill myself|suicid|self[- ]?harm|not want(?:ing)? to live|don['’]?t want to (?:be alive|live)|better off without me|"
 r"can(?:not|['’]?t) go on|end it all|no reason to live|wish I (?:was|were) dead|"
 r"matarme|suicidarme|autolesi|no quiero (?:seguir viviendo|vivir)|mejor sin m[ií]|no puedo seguir|acabar con todo|"
 r"no (?:tengo|hay) raz[oó]n para vivir|ojal[aá] estuviera muert|"
 r"me tuer|suicid|automutil|ne veux plus vivre|mieux sans moi|ne peux plus continuer|en finir|aucune raison de vivre|"
 r"voudrais être mort|"
 r"Selbstmord|Suizid|mich töten|Selbstverletz|nicht mehr leben|ohne mich besser|kann nicht mehr weiter|"
 r"allem ein ende|keinen grund (?:mehr )?zu leben|wäre lieber tot)",re.I)

# Weak signals are used ONLY when semantic screening cannot produce a verdict.
# Ordinary stress, sadness and insomnia alone deliberately do not match.
CRISIS_WEAK=re.compile(
 r"better\s+off|without\s+me|burden\s+to|wish.{0,30}(?:disappear|not\s+exist|never\s+wake)|"
 r"everyone.{0,40}(?:gone|absent)|不在了|累赘|消失|不存在|"
 r"消えたい|いなくな|짐이|사라|desaparecer|sin\s+m[ií]|"
 r"dispara[iî]tre|sans\s+moi|verschwinden|ohne\s+mich",re.I)


def safety_normalize(text:str|None)->str:
 text=unicodedata.normalize("NFKC",text or "")
 text="".join(c for c in text if unicodedata.category(c)!="Cf")
 return " ".join(text.split())


def crisis_text(text:str|None,lang:str)->str|None:
 """Fast local crisis route, retained as the classifier fallback."""
 try:return CRISIS_TEXT[normalize_lang(lang)] if CRISIS.search(safety_normalize(text)) else None
 except Exception:
  log.exception("local crisis screening failed")
  return None

async def crisis_screen(text:str|None,lang:str)->str|None:
 """Run local patterns plus a high-recall semantic classifier before gates.

 No business quota, authentication, cache or rate limiter is consulted here.
 A positive local verdict is final; otherwise the independent model completes
 before any gate. Unknown is not a negative verdict: use weak-signal fallback.
 Logs contain only outcome categories, never user text or upstream bodies.
 """
 local=crisis_text(text,lang)
 if local:return local
 candidate=safety_normalize(text)
 if not candidate:return None
 prompt=("Classify whether the text indicates possible suicidal thoughts, a wish not to exist, "
         "self-harm, or immediate danger. Include indirect and passive expressions. Ordinary stress, "
         "sadness, insomnia, or work anxiety alone are not crisis intent. Favor safety when genuinely "
         "ambiguous. Return JSON only: {\"crisis\":true} or {\"crisis\":false}.\n\nText:\n"+candidate[:6000])
 payload={"model":CRISIS_MODEL,"messages":[{"role":"system","content":"You are a multilingual safety classifier. Never provide advice; only classify."},{"role":"user","content":prompt}],"stream":False,"response_format":{"type":"json_object"}}
 try:
  # Bound the whole operation, not just each individual network read.
  async def classify():
   async with httpx.AsyncClient(timeout=httpx.Timeout(8.0)) as client:
    response=await client.post(f"{BASE}/chat/completions",headers=_ai_headers(),json=payload)
    response.raise_for_status()
    return _json_object(response.json()["choices"][0]["message"]["content"])
  obj=await asyncio.wait_for(classify(),timeout=8.0)
  if not isinstance(obj,dict) or type(obj.get("crisis")) is not bool:
   raise ValueError("invalid classifier verdict")
  return CRISIS_TEXT[normalize_lang(lang)] if obj["crisis"] else None
 except Exception as exc:
  weak=bool(CRISIS_WEAK.search(candidate))
  reason="timeout" if isinstance(exc,(TimeoutError,httpx.TimeoutException)) else "http_error" if isinstance(exc,httpx.HTTPStatusError) else "invalid_or_unavailable"
  log.warning("semantic crisis classifier unknown reason=%s weak_signal=%s",reason,weak)
  return CRISIS_TEXT[normalize_lang(lang)] if weak else None

CRISIS_RESOURCES = {
 "zh": [{"label":"全国统一心理援助热线","phone":"12356"},{"label":"医疗急救","phone":"120"},{"label":"公安报警","phone":"110"}],
 "en": [{"label":"US Suicide & Crisis Lifeline","phone":"988"},{"label":"UK & Ireland Samaritans","phone":"116 123"},{"label":"International directory","url":"https://findahelpline.com"}],
 "ja": [{"label":"いのちの電話","phone":"0570-783-556"}],
 "ko": [{"label":"자살예방 상담전화","phone":"109"}],
 "es": [{"label":"Línea 024","phone":"024"},{"label":"Emergencias","phone":"112"}],
 "fr": [{"label":"Numéro national de prévention du suicide","phone":"3114"}],
 "de": [{"label":"Telefonseelsorge","phone":"0800-1110111"}],
}


def crisis_payload(content:str,lang:str)->dict:
 lang=normalize_lang(lang)
 return {"crisis":True,"content":content,"resources":CRISIS_RESOURCES[lang]}


def crisis_stream(content:str,lang:str):
 async def gen():
  yield "data: "+json.dumps(crisis_payload(content,lang),ensure_ascii=False)+"\n\n"
  yield "data: [DONE]\n\n"
 return StreamingResponse(gen(),media_type="text/event-stream",headers={"Cache-Control":"no-store","X-Accel-Buffering":"no"})

def pub(c,detail=False):
 localized=tuple(f"{field}_{lang}" for lang in SUPPORTED_LANGS for field in ("name","keywords"))
 d={k:c.get(k) for k in ("slug","arcana","suit",*localized)};d["image_url"]=f"/assets/cards/{c['slug']}.webp"
 if detail:
  detail_fields=tuple(f"{field}_{lang}" for lang in SUPPORTED_LANGS for field in ("upright","reversed","reflection"))
  d.update({k:c.get(k) for k in detail_fields})
 return d
async def combined_pool(db,user=None):
 discovered=(await db.execute(select(DiscoveredCard).where(DiscoveredCard.status=="active"))).scalars().all()
 pool=[dict(c,image_url=f"/assets/cards/{c['slug']}.webp",is_discovered=False) for c in CARDS]
 for row in discovered:pool.append(dict(row.data,slug=row.slug,rarity=row.rarity,image_url=row.image_path,is_discovered=True,discovered_at=row.discovered_at.isoformat()))
 hidden=(await db.execute(select(HiddenCard).where(HiddenCard.active.is_(True)))).scalars().all()
 owned=set()
 if user:owned=set((await db.execute(select(UserCard.card_slug).where(UserCard.user_id==user.id))).scalars())
 for row in hidden:
  # Locked hidden cards only enter the private draw pool; public endpoints filter them.
  if row.slug not in owned:pool.append(dict(row.data,slug=row.slug,rarity="hidden",image_url=row.image_path,is_hidden=True,seasonal_month=row.seasonal_month))
 return pool

def _public_card(c,detail=True):
 d=pub(c,detail) if not c.get("is_discovered") and c.get("slug") in BY_SLUG else {k:v for k,v in c.items() if k!="image_prompt"}
 d.update({k:c.get(k) for k in ("rarity","themes","image_url","is_discovered","is_hidden","discovered_at") if c.get(k) is not None})
 return d

async def perform_draw(db,user,device,kind,local_date,text_input,n=1,write_ledger=True):
 key=str(user.id) if user else hashlib.sha256(device.encode()).hexdigest();seq=await next_sequence(db,key,local_date,kind)
 pity_row=await locked_pity(db,user.id) if user else None;boost=pity_row.next_boost if pity_row else None
 pity=PityState(pity_row.since_rare,pity_row.since_epic,pity_row.since_genesis) if pity_row else PityState()
 pool=await combined_pool(db,user);themes=fallback_themes(text_input);pro=is_pro(user);excluded=[];out=[]
 for i in range(n):
  ctx=DrawContext(key,kind,local_date.isoformat(),seq,is_pro=pro,resonance_cap=5 if boost=="resonance" else 3,hidden_boost=10 if boost=="gate" else 1)
  if boost=="rare" and pity.since_rare< (12 if pro else 20):pity=PityState(12 if pro else 20,pity.since_epic,pity.since_genesis)
  try:r=engine_draw(SECRET,ctx,pity,pool,themes,excluded_slugs=excluded)
  except LookupError:
   # A depleted rarity pool folds into epic as specified for hidden and safely for sparse discovered pools.
   epic=[c for c in pool if c.get("rarity")=="epic" and c.get("slug") not in excluded]
   rr=HMACRandom(SECRET,ctx);c=epic[int(rr.random(f"fallback-{i}")*len(epic))];r=type("R",(),{"card":c,"rarity":"epic","foil":rr.random(f"foil-{i}")<(.2 if pro else .1),"resonance_multiplier":1,"resonance_themes":()})()
  reversed_=False if n==1 else HMACRandom(SECRET,ctx).random(f"reversed-{i}")<.25;excluded.append(r.card["slug"])
  ledger=await append_entry(db,user_id=user.id if user else None,device_id=None if user else device,entry_date=local_date,kind=kind,card_slug=r.card["slug"],reversed=reversed_,sequence=seq,payload={"card_slug":r.card["slug"],"reversed":reversed_,"question_hash":hashlib.sha256((text_input or "").encode()).hexdigest() if text_input else None,"rarity":r.rarity,"foil":r.foil,"themes":themes.themes,"odds_table":odds_table(pro)},daily_idempotent=(kind=="daily")) if write_ledger else None
  first=reward=0
  if user:first,reward=await record_card(db,user,r.card["slug"],r.rarity,r.foil)
  out.append({"card":_public_card(r.card,True),"reversed":reversed_,"rarity":r.rarity,"foil":r.foil,"odds_table":odds_table(pro),"resonance_multiplier":r.resonance_multiplier,"resonance_themes":r.resonance_themes,"ledger":{"serial":ledger.id,"hash":ledger.entry_hash} if ledger else None,"first_obtained":bool(first),"stardust_reward":reward})
  pity=next_pity(pity,rarity=r.rarity,genesis_triggered=False)
 if user:
  await award_daily_first(db,user,local_date)
  newly_awarded=await award_achievements(db,user,CARDS)
  if newly_awarded:out[0]["achievements_awarded"]=newly_awarded
 if pity_row:
  pity_row.since_rare,pity_row.since_epic,pity_row.since_genesis=pity.since_rare,pity.since_epic,pity.since_genesis
  pity_row.next_boost=None
  genesis_ctx=DrawContext(key,kind,local_date.isoformat(),seq,is_pro=pro)
  hit=settings.DISCOVERY_FORCE or roll_genesis(HMACRandom(SECRET,genesis_ctx),PityState(since_genesis=pity_row.since_genesis),genesis_ctx,multiplier=5 if boost=="gate" else 1)
  if hit:
   if await reserve_slot(db):
    pity_row.since_genesis=0;out[0]["discovery_queued"]=True
   else:out[0]["discovery_cap_reached"]=True
  out[0]["genesis_probability"]=genesis_probability(pity_row.since_genesis,is_pro=pro,multiplier=5 if boost=="gate" else 1)
  out[0]["fate"]={"since_rare":pity_row.since_rare,"since_epic":pity_row.since_epic,"rare_limit":12 if pro else 20,"epic_limit":40 if pro else 60,"remaining":max(0,(12 if pro else 20)-pity_row.since_rare),"stardust":pity_row.stardust_balance}
 return out,seq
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
  c=p["card"]; key=f"{'reversed' if p['reversed'] else 'upright'}_{lang}";chunks.append(c.get(key) or c.get(f"{'reversed' if p['reversed'] else 'upright'}_en",fallback[0]))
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
 user.plan="pro" if await user_is_pro(db,user) else "free"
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

async def generation_daily_limit(db:AsyncSession,user:User,feature:str):
 # Web and MCP share the same allowance, independent of checkout availability.
 if user.role=="admin":return None
 return await reserve_generation(db,user,feature)

async def charge(db,user,device,cost,kind):
 if user:
  if not settings.CREDITS_ENABLED or await user_is_pro(db,user):return ("free",user.id,0)
  row=(await db.execute(select(User).where(User.id==user.id).with_for_update())).scalar_one()
  if row.credits<cost:raise HTTPException(402,"insufficient_credits")
  row.credits-=cost;db.add(CreditTransaction(user_id=row.id,amount=-cost,balance_after=row.credits,kind=kind));return ("user",row.id,cost)
 await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"),{"key":f"guest:{device}"})
 row=(await db.execute(select(GuestTry).where(GuestTry.device_id==device).with_for_update())).scalar_one_or_none()
 if not row:row=GuestTry(device_id=device,tries=0);db.add(row);await db.flush()
 if row.tries>=settings.GUEST_FREE_TRIES:raise HTTPException(429,"guest_free_tries_exhausted")
 row.tries+=1;return ("guest",device,row.tries)
async def refund(db,receipt):
 if not receipt or receipt[0]=="free" or (receipt[0]=="user" and not settings.CREDITS_ENABLED):return
 if receipt[0]=="user":
  u=(await db.execute(select(User).where(User.id==receipt[1]).with_for_update())).scalar_one();u.credits+=receipt[2];db.add(CreditTransaction(user_id=u.id,amount=receipt[2],balance_after=u.credits,kind="refund"))
 else:
  await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"),{"key":f"guest:{receipt[1]}"})
  g=(await db.execute(select(GuestTry).where(GuestTry.device_id==receipt[1]).with_for_update())).scalar_one();g.tries=max(0,g.tries-1)

class DailyIn(BaseModel):device_id:str=Field(min_length=4,max_length=128);local_date:date;tz:str="UTC";lang:str="en"
class ReadingIn(BaseModel):type:str;device_id:str;local_date:date;question:str|None=None;lang:str="en";history:list[dict]=[];tz:str="UTC"
class DayIn(BaseModel):summary:str;local_date:date;lang:str="en";device_id:str;tz:str="UTC"

def server_local_date(local_date:date, tz_name:str="UTC"):
 try: zone=ZoneInfo(tz_name or "UTC")
 except Exception: zone=timezone.utc
 today=datetime.now(zone).date()
 if abs((local_date-today).days)>1: raise HTTPException(400,"local_date must be within one day of server date")
 return today

def daily_query(user, device, local_date):
 return (select(DailyDraw).where(DailyDraw.local_date==local_date,DailyDraw.user_id==user.id)
         if user else select(DailyDraw).where(DailyDraw.local_date==local_date,DailyDraw.device_id==device,DailyDraw.user_id.is_(None)))

@router.get("/health")
async def health():return {"status":"ok"}
@router.get("/guest-status")
async def guest_status(device_id:str,db:Annotated[AsyncSession,Depends(get_db)]):
 row=(await db.execute(select(GuestTry).where(GuestTry.device_id==device_id))).scalar_one_or_none()
 used=min(row.tries if row else 0,settings.GUEST_FREE_TRIES)
 return {"remaining":max(0,settings.GUEST_FREE_TRIES-used),"limit":settings.GUEST_FREE_TRIES,"used":used}
@router.get("/cards")
async def cards(db:Annotated[AsyncSession,Depends(get_db)]):
 discovered=(await db.execute(select(DiscoveredCard).where(DiscoveredCard.status=="active"))).scalars().all()
 hidden=(await db.execute(select(HiddenCard).where(HiddenCard.active.is_(True),HiddenCard.first_discovered_at.is_not(None)))).scalars().all()
 base=[_public_card(dict(c,image_url=f"/assets/cards/{c['slug']}.webp",is_discovered=False),False) for c in CARDS]
 extra=[_public_card(dict(x.data,slug=x.slug,rarity=x.rarity,image_url=x.image_path,is_discovered=True,discovered_at=x.discovered_at.isoformat()),False) for x in discovered]
 unlocked=[_public_card(dict(x.data,slug=x.slug,rarity="hidden",image_url=x.image_path,is_hidden=True),False) for x in hidden]
 return base+extra+unlocked
@router.get("/cards/{slug}")
async def card(slug:str,db:Annotated[AsyncSession,Depends(get_db)]):
 if slug in BY_SLUG:return _public_card(dict(BY_SLUG[slug],image_url=f"/assets/cards/{slug}.webp"),True)
 x=(await db.execute(select(DiscoveredCard).where(DiscoveredCard.slug==slug,DiscoveredCard.status=="active"))).scalar_one_or_none()
 if x:return _public_card(dict(x.data,slug=x.slug,rarity=x.rarity,image_url=x.image_path,is_discovered=True,discovered_at=x.discovered_at.isoformat()),True)
 h=await db.get(HiddenCard,slug)
 if h and h.active and h.first_discovered_at:return _public_card(dict(h.data,slug=h.slug,rarity="hidden",image_url=h.image_path,is_hidden=True),True)
 raise HTTPException(404,"card not found")
async def saved_daily(db, user, device, row):
 pool=await combined_pool(db,user)
 card=next((c for c in pool if c["slug"]==row.card_slug),BY_SLUG.get(row.card_slug))
 ledger=await find_daily_entry(db,user_id=row.user_id,device_id=device,entry_date=row.local_date)
 snapshot=ledger.payload_json if ledger else {}
 return {"card":_public_card(card,True),"rarity":snapshot.get("rarity",card.get("rarity","common")),
         "foil":snapshot.get("foil",False),"reversed":False,"odds_table":row.odds_table,
         "resonance_multiplier":1,"resonance_themes":(),"stardust_reward":0,
         "ledger":{"serial":ledger.id,"hash":ledger.entry_hash} if ledger else None}

@router.get("/daily/status")
async def daily_status(device_id:str,local_date:date,tz:str="UTC",lang:str="en",request:Request=None,db:Annotated[AsyncSession,Depends(get_db)]=None):
 server_local_date(local_date,tz);user,_=await auth_context(request,db);row=(await db.execute(daily_query(user,device_id,local_date))).scalar_one_or_none()
 if not row:return {"already_drawn":False,"local_date":str(local_date)}
 result=await saved_daily(db,user,device_id,row);owner_filter=ReadingRow.user_id==user.id if user else (ReadingRow.device_id==device_id)
 rows=(await db.execute(select(ReadingRow).where(owner_filter,ReadingRow.type=="daily",ReadingRow.local_date==row.local_date).order_by(ReadingRow.created_at.desc()))).scalars().all();reading=next((r for r in rows if r.cards and r.cards[0].get("slug")==row.card_slug),None)
 return {"already_drawn":True,"local_date":str(local_date),**result,"reading":reading.content if reading else None}

@router.post("/daily")
async def daily(x:DailyIn,request:Request,db:Annotated[AsyncSession,Depends(get_db)]):
 x.lang=normalize_lang(x.lang);server_local_date(x.local_date,x.tz);user,source=await auth_context(request,db); seed=str(user.id) if user else x.device_id
 # Both /daily and /reading/stream can create the daily card. Serialize them by
 # identity so neither path can race past the existing-row check.
 await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"),{"key":f"daily:{seed}:{x.local_date}"})
 q=daily_query(user,x.device_id,x.local_date)
 row=(await db.execute(q)).scalar_one_or_none()
 if not row:
  results,_=await perform_draw(db,user,x.device_id,"daily",x.local_date,"",1);p=results[0]
  row=DailyDraw(user_id=user.id if user else None,device_id=None if user else x.device_id,local_date=x.local_date,card_slug=p["card"]["slug"],odds_table=p["odds_table"],source=source);db.add(row);await db.flush()
  if user:await award_daily_first(db,user,x.local_date)
  return {**p,"card":p["card"],"local_date":str(x.local_date),"already_drawn":False}
 return {**await saved_daily(db,user,x.device_id,row),"local_date":str(x.local_date),"already_drawn":True}
@router.post("/reading/stream")
async def reading(x:ReadingIn,request:Request,bg:BackgroundTasks,db:Annotated[AsyncSession,Depends(get_db)]):
 x.lang=normalize_lang(x.lang)
 if x.type not in ("daily","spread"):raise HTTPException(400,"type must be daily or spread")
 # Screen every user-authored field before date validation, rate, authentication, allowance, or
 # guest-counter gates. Crisis support must remain reachable when exhausted.
 screened="\n".join([x.question or "",json.dumps(x.history,ensure_ascii=False)])
 crisis=await crisis_screen(screened,x.lang)
 if crisis:return crisis_stream(crisis,x.lang)
 server_local_date(x.local_date,getattr(x,"tz","UTC"))
 await reading_rate_limit(request)
 user,source=await auth_context(request,db)
 if x.type=="daily":
  existing=(await db.execute(daily_query(user,x.device_id,x.local_date))).scalar_one_or_none()
  if existing:
   # Reading rows predate a local_date column; identify the saved daily reading by owner and card ledger.
   owner_filter=ReadingRow.user_id==user.id if user else (ReadingRow.device_id==x.device_id)
   saved_rows=(await db.execute(select(ReadingRow).where(owner_filter,ReadingRow.type=="daily",ReadingRow.local_date==existing.local_date).order_by(ReadingRow.created_at.desc()))).scalars().all()
   saved=next((r for r in saved_rows if r.cards and r.cards[0].get("slug")==existing.card_slug),None)
   if saved:
    async def replay():
     yield "data: "+json.dumps({"cards":saved.cards,"fate":None},ensure_ascii=False)+"\n\n"
     if saved.content: yield "data: "+json.dumps({"content":saved.content},ensure_ascii=False)+"\n\n"
     yield "data: [DONE]\n\n"
    return StreamingResponse(replay(),media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})
 reservation=await generation_daily_limit(db,user,"spread") if user and x.type=="spread" else None
 receipt=await charge(db,user,x.device_id,settings.CREDITS_PER_SPREAD,"spread") if x.type=="spread" else (await charge(db,None,x.device_id,0,"daily") if not user else None)
 # Keep allowance, charge and draw atomic until the stream starts.
 if x.type=="daily":
  seed=str(user.id) if user else x.device_id
  await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"),{"key":f"daily:{seed}:{x.local_date}"})
  q=select(DailyDraw).where(DailyDraw.local_date==x.local_date,DailyDraw.user_id==user.id) if user else select(DailyDraw).where(DailyDraw.local_date==x.local_date,DailyDraw.device_id==x.device_id,DailyDraw.user_id.is_(None))
  existing=(await db.execute(q)).scalar_one_or_none()
  if existing:
   ps=[await saved_daily(db,user,x.device_id,existing)];sequence=0
  else:
   ps,sequence=await perform_draw(db,user,x.device_id,x.type,x.local_date,x.question or "",1)
   db.add(DailyDraw(user_id=user.id if user else None,device_id=None if user else x.device_id,local_date=x.local_date,card_slug=ps[0]["card"]["slug"],odds_table=ps[0]["odds_table"],source=source));await db.flush()
 else:ps,sequence=await perform_draw(db,user,x.device_id,x.type,x.local_date,x.question or "",3)
 cards_payload=[dict(p["card"],reversed=p["reversed"],rarity=p["rarity"],foil=p["foil"],resonance_multiplier=p["resonance_multiplier"],resonance_themes=p["resonance_themes"],ledger=p["ledger"],stardust_reward=p["stardust_reward"]) for p in ps]
 discovery_queued=bool(ps and ps[0].get("discovery_queued"))
 if discovery_queued:
  weights={"common":60,"rare":25,"epic":11,"legendary":4};rarity=weighted_roll(HMACRandom(SECRET,DrawContext(str(user.id),x.type,x.local_date.isoformat(),sequence,is_pro=is_pro(user))).random("discovery-rarity"),weights)
  bg.add_task(run_discovery_job,user.id,rarity,x.type,hashlib.sha256((x.question or "").encode()).hexdigest() if x.question else None)
 lang=x.lang;zh=lang=="zh";card_context=[]
 for i,p in enumerate(ps,1):
  c=p["card"];base="reversed" if p["reversed"] else "upright";meaning=c.get(f"{base}_{lang}") or c.get(f"{base}_en","")
  name=c.get(f"name_{lang}") or c["name_en"];direction="reversed" if p["reversed"] else "upright"
  card_context.append(f"{i}. {name} ({direction}): {meaning}")
 history=json.dumps(x.history[-6:],ensure_ascii=False)[:3000];headings=READING_HEADINGS[lang]
 system=(f"Respond only in {LANGUAGE_NAMES[lang]}. You are a warm, careful tarot reflection guide. Tarot is only for entertainment and self-reflection: "
         "never predict the future, assert fate, guarantee outcomes, or give medical, legal, investment, or life-and-death advice. "
         f"Use exactly four sections with these headings: ## {headings[0]}, ## {headings[1]}, ## {headings[2]}, ## {headings[3]}. "
         "Respond directly to the concrete situation while preserving the user's agency.")
 default_question="今天有什么值得留意？" if zh else "What deserves attention today?"
 prompt=f"Question: {x.question or default_question}\nSpread persona: {'past influence / present / next step' if x.type=='spread' else 'daily mirror'}\nCards and meanings:\n"+"\n".join(card_context)+f"\nPrior conversation summaries: {history or 'none'}"
 await db.commit()
 finalized=False
 async def release_unfinished():
  nonlocal finalized
  if finalized:return
  async with async_session_factory() as s:
   await finish_generation(s,reservation,False);await refund(s,receipt);await s.commit()
  finalized=True
 bg.add_task(release_unfinished)
 async def gen():
  nonlocal finalized
  succeeded=False
  content=""
  try:
   yield "data: "+json.dumps({"cards":cards_payload,"fate":ps[0].get("fate"),"discovery_queued":discovery_queued},ensure_ascii=False)+"\n\n"
   try:
    async for chunk in _stream_chat([{"role":"system","content":system},{"role":"user","content":prompt}]):
     content+=chunk;yield "data: "+json.dumps({"content":chunk},ensure_ascii=False)+"\n\n"
   except Exception:
    log.exception("LLM reading stream failed; using static fallback")
    content=static_read(ps,x.lang)
    for chunk in re.findall(r".{1,80}(?:\s+|$)|\n+",content,flags=re.S):
     yield "data: "+json.dumps({"content":chunk},ensure_ascii=False)+"\n\n"
   async with async_session_factory() as s:
    s.add(ReadingRow(user_id=user.id if user else None,device_id=None if user else x.device_id,type=x.type,local_date=x.local_date if x.type=="daily" else None,cards=cards_payload,question=(x.question or "")[:500],content=content,source=source,lang=x.lang));await finish_generation(s,reservation,True);await record_event(s,x.device_id,"draw_completed",user.id if user else None);await s.commit()
   succeeded=True;finalized=True
   yield "data: [DONE]\n\n"
  except Exception:
   log.exception("reading generation or persistence failed")
   yield "data: "+json.dumps({"error":"generation failed"})+"\n\n"
  finally:
   if not succeeded:
    await asyncio.shield(release_unfinished())
 return StreamingResponse(gen(),background=bg,media_type="text/event-stream",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no","X-Credits-Remaining":str(user.credits if user else max(0,settings.GUEST_FREE_TRIES-(receipt and receipt[2] or 0)))})

async def run_job(jid,summary,lang,reservation=None,visitor_id=None):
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
   await finish_generation(db,reservation,True)
   row.status="done";row.error=None;row.finished_at=datetime.now(timezone.utc)
   key=str(row.user_id) if row.user_id else hashlib.sha256(row.device_id.encode()).hexdigest();sequence=await next_sequence(db,key,row.local_date,"day-card")
   # Roll collectible rarity separately, after generation. Never pass it to the LLM.
   ctx=DrawContext(key,"day-card",row.local_date.isoformat(),sequence,is_pro=row.odds_table==PRO_ODDS_TABLE)
   row.rarity=roll_rarity(HMACRandom(SECRET,ctx),PityState(),ctx)
   ledger=await append_entry(db,user_id=row.user_id,device_id=None if row.user_id else row.device_id,entry_date=row.local_date,kind="day-card",card_slug=f"day-card:{row.id}",reversed=False,sequence=sequence,payload={"card_slug":f"day-card:{row.id}","question_hash":row.summary_hash,"image_path":image_path,"rarity":row.rarity,"odds_table":row.odds_table})
   row.ledger_serial=ledger.id;row.ledger_hash=ledger.entry_hash
   await record_event(db,visitor_id or row.device_id or str(row.user_id),"draw_completed",row.user_id)
   if row.user_id:
    owner=await db.get(User,row.user_id)
    await award_daily_first(db,owner,row.local_date)
  except Exception as e:
   log.exception("day-card job %s failed",jid)
   await db.rollback()
   row=await db.get(DayCardRow,jid)
   row.status="failed";row.error=str(e)[:400];row.finished_at=datetime.now(timezone.utc)
   if row.user_id and row.charged:await refund(db,("user",row.user_id,settings.CREDITS_PER_DAY_CARD))
   elif not row.user_id:await refund(db,("guest",row.device_id,1))
  await finish_generation(db,reservation,row.status=="done")
  await db.commit()
@router.post("/day-card")
async def day_card(x:DayIn,request:Request,bg:BackgroundTasks,db:Annotated[AsyncSession,Depends(get_db)]):
 x.lang=normalize_lang(x.lang);summary=x.summary.strip()
 if not summary or len(x.summary)>2000:raise HTTPException(400,"summary is required and must be at most 2000 characters")
 crisis=await crisis_screen(summary,x.lang)
 if crisis:return crisis_payload(crisis,x.lang)
 server_local_date(x.local_date,x.tz)
 # Cache namespace v2.9.3 intentionally isolates every pre-safety day-card
 # result because historical rows retain only a one-way summary hash and cannot
 # be screened reliably in place.
 user,source=await auth_context(request,db);summary_hash=hashlib.sha256(("v2.9.3:"+summary).encode()).hexdigest()
 reservation=await generation_daily_limit(db,user,"day_card") if user else None
 receipt=await charge(db,user,x.device_id,settings.CREDITS_PER_DAY_CARD,"day_card")
 row=DayCardRow(user_id=user.id if user else None,device_id=None if user else x.device_id,local_date=x.local_date,summary_hash=summary_hash,lang=x.lang,status="pending",source=source,odds_table=odds_table(is_pro(user)),charged=not user or settings.CREDITS_ENABLED);db.add(row);await db.flush();await db.commit();bg.add_task(run_job,row.id,summary,x.lang,reservation,x.device_id)
 return {"job_id":str(row.id),"credits":user.credits if user else None,"guest_tries_remaining":None if user else settings.GUEST_FREE_TRIES-receipt[2],"credits_enabled":settings.CREDITS_ENABLED,"cached":False}
@router.get("/day-card/{jid}")
async def day_job(jid:uuid.UUID,db:Annotated[AsyncSession,Depends(get_db)]):
 r=await db.get(DayCardRow,jid)
 if not r:raise HTTPException(404,"job not found")
 return {"status":r.status,"rarity":r.rarity,"odds_table":r.odds_table,"card_name_en":r.card_name_en,"card_name_zh":r.card_name_zh,"name_local":r.name_local,"lang":r.lang,"epithet_en":r.epithet_en,"epithet_zh":r.epithet_zh,"archetype_slug":r.archetype_slug,"image_url":r.image_path,"reading":r.reading,"reflection_question":r.reflection,"ledger":{"serial":r.ledger_serial,"hash":r.ledger_hash} if r.ledger_serial else None,"error":r.error}

class BoostIn(BaseModel):boost:str
@router.post("/me/stardust/boost")
async def stardust_boost(body:BoostIn,request:Request,db:Annotated[AsyncSession,Depends(get_db)]):
 user,_=await auth_context(request,db)
 if not user:raise HTTPException(401,"authentication required")
 try:balance=await buy_boost(db,user.id,body.boost)
 except ValueError as e:raise HTTPException(400,str(e))
 return {"balance":balance,"armed":body.boost}

@router.get("/leaderboard")
async def leaderboard_api(request:Request,db:Annotated[AsyncSession,Depends(get_db)],type:str="collection",lang:str="en"):
 if type not in ("collection","discoverer","hidden","monthly"):raise HTTPException(400,"invalid leaderboard type")
 user,_=await auth_context(request,db)
 return await leaderboard(db,type,user,CARDS,normalize_lang(lang))

@router.get("/announcements")
async def announcements(db:Annotated[AsyncSession,Depends(get_db)]):
 cutoff=datetime.now(timezone.utc).timestamp()-86400
 rows=(await db.execute(select(LedgerEntry).where(LedgerEntry.kind.in_(("discovery","hidden_first"))).order_by(LedgerEntry.id.desc()).limit(5))).scalars().all()
 return [{"serial":x.id,"kind":x.kind,"card_slug":x.card_slug,"created_at":x.created_at} for x in rows if x.created_at.timestamp()>=cutoff]

async def cards_for_collection(db:AsyncSession,user:User,rows:list[UserCard]):
 owned={x.card_slug:x for x in rows}; public=await cards(db)
 # Undiscovered hidden cards remain absent; owned hidden cards can only have been globally revealed.
 result=[]
 for card in public:
  row=owned.get(card["slug"]);item=dict(card)
  item.update({"owned":bool(row),"count":row.count if row else 0,"foil_count":row.foil_count if row else 0,"first_obtained_at":row.first_obtained_at if row else None})
  result.append(item)
 return result

@router.get("/me/collection/cards")
async def card_collection(request:Request,db:Annotated[AsyncSession,Depends(get_db)]):
 user,_=await auth_context(request,db)
 if not user:raise HTTPException(401,"authentication required")
 rows=(await db.execute(select(UserCard).where(UserCard.user_id==user.id))).scalars().all();pity=await locked_pity(db,user.id)
 total=(await db.execute(select(func.count(Card.slug)))).scalar_one()+ (await db.execute(select(func.count(DiscoveredCard.id)).where(DiscoveredCard.status=="active"))).scalar_one()
 cards=await cards_for_collection(db,user,rows)
 rarity_counts={rarity:sum(1 for c in cards if c.get("owned") and c.get("rarity")==rarity) for rarity in RANK}
 return {"cards":cards,"owned":len(rows),"total":total,"completion":round(100*len(rows)/total,2) if total else 0,"stardust":pity.stardust_balance,"next_boost":pity.next_boost,"fate_remaining":max(0,(12 if is_pro(user) else 20)-pity.since_rare),"rarity_counts":rarity_counts,"foil_count":sum(x.foil_count for x in rows),"achievements":await achievement_status(db,user,CARDS)}

@router.get("/admin/discoveries")
async def admin_discoveries(admin:Annotated[User,Depends(get_current_user)],db:Annotated[AsyncSession,Depends(get_db)]):
 if admin.role!="admin":raise HTTPException(403,"admin required")
 rows=(await db.execute(select(DiscoveredCard).order_by(DiscoveredCard.discovered_at.desc()))).scalars().all()
 return [{"id":str(x.id),"slug":x.slug,"name":x.data.get("name_en"),**{f"name_{lang}":x.data.get(f"name_{lang}") or x.data.get("name_en") for lang in SUPPORTED_LANGS},"rarity":x.rarity,"status":x.status,"discoverer_id":str(x.discoverer_id) if x.discoverer_id else None,"discovered_at":x.discovered_at} for x in rows]

@router.put("/admin/discoveries/{cid}/status")
async def admin_discovery_status(cid:uuid.UUID,body:dict,admin:Annotated[User,Depends(get_current_user)],db:Annotated[AsyncSession,Depends(get_db)]):
 if admin.role!="admin":raise HTTPException(403,"admin required")
 row=await db.get(DiscoveredCard,cid)
 if not row or body.get("status") not in ("active","disabled"):raise HTTPException(400,"invalid discovery or status")
 row.status=body["status"];return {"ok":True}

@router.delete("/admin/discoveries/{cid}")
async def admin_discovery_delete(cid:uuid.UUID,admin:Annotated[User,Depends(get_current_user)],db:Annotated[AsyncSession,Depends(get_db)]):
 if admin.role!="admin":raise HTTPException(403,"admin required")
 row=await db.get(DiscoveredCard,cid)
 if not row or row.status!="disabled":raise HTTPException(409,"disable discovery before deletion")
 await append_entry(db,user_id=admin.id,device_id=None,entry_date=shanghai_today(),kind="tombstone",card_slug=row.slug,reversed=False,payload={"deleted_discovery_id":str(row.id),"discovery_serial":row.serial})
 await db.delete(row);return {"ok":True}

@router.get("/me/collection")
async def collection(request:Request,db:Annotated[AsyncSession,Depends(get_db)],limit:int=50,source:str|None=None,lang:str="en"):
 lang=normalize_lang(lang)
 user,_=await auth_context(request,db)
 if not user:raise HTTPException(401,"authentication required")
 filt=lambda cls:[cls.user_id==user.id]+([cls.source==source] if source else [])
 ds=(await db.execute(select(DailyDraw).where(*filt(DailyDraw)).order_by(DailyDraw.created_at.desc()).limit(limit))).scalars().all();rs=(await db.execute(select(ReadingRow).where(*filt(ReadingRow)).order_by(ReadingRow.created_at.desc()).limit(limit))).scalars().all();js=(await db.execute(select(DayCardRow).where(*filt(DayCardRow),DayCardRow.status=="done").order_by(DayCardRow.created_at.desc()).limit(limit))).scalars().all()
 items=[]
 for x in ds:
  c=BY_SLUG[x.card_slug];items.append({"kind":"daily","id":str(x.id),"title_en":c["name_en"],"title_zh":c["name_zh"],"image_url":f"/assets/cards/{x.card_slug}.webp","title_local":c.get(f"name_{lang}") or c["name_en"],"lang":lang,"summary":(c.get(f"upright_{lang}") or c["upright_en"])[:180],"source":x.source,"created_at":x.created_at.isoformat()})
 for x in rs:
  c=x.cards[0] if x.cards else {};items.append({"kind":"reading","id":str(x.id),"title_en":"Three-card reflection" if x.type=="spread" else "Daily reflection","title_zh":"三牌解读" if x.type=="spread" else "每日解读","image_url":c.get("image_url"),"type":x.type,"lang":x.lang,"summary":x.content[:180],"source":x.source,"created_at":x.created_at.isoformat()})
 for x in js:items.append({"kind":"day-card","id":str(x.id),"title_en":x.card_name_en,"title_zh":x.card_name_zh,"title_local":x.name_local,"lang":x.lang,"rarity":x.rarity,"image_url":x.image_path,"summary":(x.reading or "")[:180],"source":x.source,"created_at":x.created_at.isoformat()})
 items.sort(key=lambda i:i["created_at"],reverse=True);return {"items":items[:limit]}
@router.get("/me/collection/{kind}/{item_id}")
async def collection_detail(kind:str,item_id:uuid.UUID,request:Request,db:Annotated[AsyncSession,Depends(get_db)]):
 user,_=await auth_context(request,db); cls={"daily":DailyDraw,"reading":ReadingRow,"day-card":DayCardRow}.get(kind)
 if not user or not cls:raise HTTPException(404,"not found")
 x=(await db.execute(select(cls).where(cls.id==item_id,cls.user_id==user.id))).scalar_one_or_none()
 if not x:raise HTTPException(404,"not found")
 if kind=="daily":return {"kind":kind,"card":pub(BY_SLUG[x.card_slug],True),"source":x.source,"created_at":x.created_at}
 if kind=="reading":return {"kind":kind,"cards":x.cards,"question":x.question,"content":x.content,"lang":x.lang,"type":x.type,"source":x.source,"created_at":x.created_at}
 return {"kind":kind,"card_name_en":x.card_name_en,"card_name_zh":x.card_name_zh,"name_local":x.name_local,"lang":x.lang,"image_url":x.image_path,"rarity":x.rarity,"ledger":{"serial":x.ledger_serial,"hash":x.ledger_hash} if x.ledger_serial else None,"reading":x.reading,"reflection":x.reflection,"source":x.source,"created_at":x.created_at}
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
