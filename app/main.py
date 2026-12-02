from __future__ import annotations
import asyncio, html, json, os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text
from app.config import settings
from app.i18n import HTML_LANGS, SUPPORTED_LANGS, normalize_lang
from app.database import Base, async_session_factory, engine
from app.models import Card, HiddenCard
from app.routers import admin, analytics, auth, billing, credits, oauth, redeem, ledger
from app.services.auth_service import backfill_signup_credits, seed_admin
from app.services.ledger_service import compute_merkle_root
from app.tarot_api import CARDS, BY_SLUG, DATA, router as tarot_router

ROOT=Path(__file__).parents[1]; DIST=ROOT/"frontend/dist"
SITE_URL="https://tarot.maxime-she.site"
SEO_STYLE="""*{box-sizing:border-box}html{scroll-padding-top:80px}body{margin:0;background:#050817;color:#eee;font-family:system-ui,-apple-system,sans-serif;line-height:1.7;overflow-x:hidden}main{max-width:1000px;margin:48px auto;padding:24px}a{color:#e6c36a;min-height:40px}h1,h2{font-family:Georgia,serif;color:#f7e7b1;scroll-margin-top:80px}.card-detail{display:grid;grid-template-columns:minmax(220px,300px) minmax(0,1fr);gap:36px;align-items:start}.card-detail img{width:100%;border:1px solid #9f7b35;border-radius:12px}.keywords{color:#e6c36a;overflow-wrap:anywhere}.card-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:18px;padding:0;list-style:none}.card-list a{display:block;border:1px solid #3b3158;border-radius:8px;text-decoration:none;background:#0b1027;overflow:hidden}.card-list img{display:block;width:100%;aspect-ratio:2/3;object-fit:cover;background:#151e42}.card-list span{display:grid;place-items:center;min-height:48px;padding:6px;text-align:center}@media(max-width:650px){main{width:100%;margin:20px auto;padding:16px}h1{font-size:34px;line-height:1.15}.card-detail{grid-template-columns:1fr}.card-detail img{max-width:280px;margin:auto}.card-list{grid-template-columns:repeat(3,minmax(0,1fr));gap:9px}.card-list span{font-size:13px}.keywords{white-space:normal}}"""

def _head(title:str,description:str,canonical:str,image:str|None=None)->str:
 title=html.escape(title);description=html.escape(description,quote=True);canonical=html.escape(canonical,quote=True)
 og_image=f'<meta property="og:image" content="{html.escape(image,quote=True)}">' if image else ""
 return f'''<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><meta name="description" content="{description}"><meta property="og:title" content="{title}"><meta property="og:description" content="{description}">{og_image}<link rel="canonical" href="{canonical}"><style>{SEO_STYLE}</style>'''

def _page(head:str,body:str,lang:str="zh")->str:
 return f'<!doctype html><html lang="{HTML_LANGS[lang]}"><head>{head}</head><body><main>{body}</main></body></html>'
async def merkle_scheduler():
 while True:
  now=datetime.now(ZoneInfo("Asia/Shanghai"));target=now.replace(hour=0,minute=10,second=0,microsecond=0)
  if target<=now:target+=timedelta(days=1)
  await asyncio.sleep((target-now).total_seconds())
  try:
   async with async_session_factory() as db:
    await compute_merkle_root(db,(target-timedelta(days=1)).date());await db.commit()
  except Exception:
   import logging;logging.getLogger(__name__).exception("daily Merkle root computation failed")

@asynccontextmanager
async def lifespan(app):
 async with engine.begin() as conn:
  await conn.run_sync(Base.metadata.create_all)
  # Existing installations predate localized day-card names; keep this startup migration idempotent.
  await conn.execute(text("ALTER TABLE day_cards ADD COLUMN IF NOT EXISTS name_local VARCHAR(120)"))
  await conn.execute(text("ALTER TABLE day_cards ADD COLUMN IF NOT EXISTS lang VARCHAR(8) DEFAULT 'en'"))
  await conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS plan VARCHAR(20) NOT NULL DEFAULT 'free'"))
  await conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS leaderboard_public BOOLEAN NOT NULL DEFAULT TRUE"))
  await conn.execute(text("ALTER TABLE stardust_ledger ADD COLUMN IF NOT EXISTS kind VARCHAR(32)"))
  await conn.execute(text("ALTER TABLE stardust_ledger ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(120)"))
  await conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_stardust_user_idempotency ON stardust_ledger(user_id,idempotency_key) WHERE idempotency_key IS NOT NULL"))
  await conn.execute(text("ALTER TABLE day_cards ADD COLUMN IF NOT EXISTS ledger_serial INTEGER"))
  await conn.execute(text("ALTER TABLE day_cards ADD COLUMN IF NOT EXISTS ledger_hash VARCHAR(64)"))
  # PostgreSQL permissions make the audit ledger append-only even if an application path is added later.
  await conn.execute(text("""CREATE OR REPLACE FUNCTION reject_ledger_mutation() RETURNS trigger AS $$ BEGIN RAISE EXCEPTION 'ledger_entries is append-only'; END; $$ LANGUAGE plpgsql"""))
  await conn.execute(text("DROP TRIGGER IF EXISTS ledger_entries_append_only ON ledger_entries"))
  await conn.execute(text("CREATE TRIGGER ledger_entries_append_only BEFORE UPDATE OR DELETE ON ledger_entries FOR EACH ROW EXECUTE FUNCTION reject_ledger_mutation()"))
 async with async_session_factory() as db:
  async with db.begin():
   await seed_admin(db)
   await backfill_signup_credits(db)
   if not (await db.execute(select(Card.slug).limit(1))).scalar_one_or_none():db.add_all([Card(slug=c["slug"],data=c) for c in CARDS])
   if not (await db.execute(select(HiddenCard.slug).limit(1))).scalar_one_or_none():
    hidden=json.loads((ROOT/"data/hidden_cards.json").read_text())
    db.add_all([HiddenCard(slug=c["slug"],data=c,image_path=f"/assets/hidden/{c['slug']}.webp") for c in hidden])
 task=asyncio.create_task(merkle_scheduler())
 try:yield
 finally:task.cancel()
app=FastAPI(title=settings.APP_NAME,version="2.9.1",lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=settings.CORS_ORIGINS,allow_credentials=True,allow_methods=["*"],allow_headers=["*"])
app.include_router(auth.router,prefix="/api/v1");app.include_router(oauth.router,prefix="/api/v1");app.include_router(admin.router,prefix="/api/v1");app.include_router(analytics.router,prefix="/api/v1");app.include_router(redeem.router,prefix="/api/v1");app.include_router(billing.router,prefix="/api/v1");app.include_router(credits.router);app.include_router(ledger.router);app.include_router(tarot_router)
@app.exception_handler(HTTPException)
async def http_error(req:Request,exc:HTTPException):
 return JSONResponse(exc.detail if isinstance(exc.detail,dict) else {"error":exc.detail},status_code=exc.status_code)
@app.get("/health")
async def health():return {"status":"ok"}
@app.get("/api/v1/auth/providers")
async def providers():
 def enabled(v):return bool(v and v.lower() not in {"placeholder","changeme","change-me"})
 return {"github":enabled(settings.GITHUB_CLIENT_ID) and enabled(settings.GITHUB_CLIENT_SECRET),"google":enabled(settings.GOOGLE_CLIENT_ID) and enabled(settings.GOOGLE_CLIENT_SECRET)}
@app.get("/assets/cards/{slug}.webp")
async def card_image(slug:str):
 p=ROOT/"assets/cards"/f"{slug}.webp"
 if p.exists():return FileResponse(p,media_type="image/webp")
 c=BY_SLUG.get(slug);name=html.escape(c["name_en"] if c else "Arcana")
 svg=f'''<svg xmlns="http://www.w3.org/2000/svg" width="720" height="1080"><rect width="100%" height="100%" fill="#070c20"/><rect x="35" y="35" width="650" height="1010" rx="24" fill="none" stroke="#d5ad57" stroke-width="5"/><circle cx="360" cy="440" r="170" fill="none" stroke="#d5ad57" stroke-width="3"/><text x="360" y="900" fill="#f7e7b1" font-size="42" font-family="serif" text-anchor="middle">{name}</text></svg>'''
 return HTMLResponse(svg,media_type="image/svg+xml")
app.mount("/assets/daycards",StaticFiles(directory=DATA/"daycards"),name="daycards")
(DATA/"discovered").mkdir(parents=True,exist_ok=True);(DATA/"hidden").mkdir(parents=True,exist_ok=True)
app.mount("/assets/discovered",StaticFiles(directory=DATA/"discovered"),name="discovered")
app.mount("/assets/hidden",StaticFiles(directory=DATA/"hidden"),name="hidden")
@app.get("/skill/tarot-day-card.md")
async def old_skill():return FileResponse(ROOT/"skill/tarot-day-card.md",filename="tarot-day-card.md")
@app.get("/downloads/tarot-mcp-skill.tar.gz")
async def skill_bundle():return FileResponse(ROOT/"static/tarot-mcp-skill.tar.gz",media_type="application/gzip",filename="tarot-mcp-skill.tar.gz")
SEO_COPY={
 "zh":{"index":"78 张塔罗牌牌义","back":"返回首页","all":"全部 78 张牌","home":"首页","keywords":"关键词","upright":"正位牌义","reversed":"逆位牌义","reflection":"反思问题","meaning":"塔罗牌义"},
 "en":{"index":"Meanings of 78 Tarot Cards","back":"Back to home","all":"All 78 cards","home":"Home","keywords":"Keywords","upright":"Upright meaning","reversed":"Reversed meaning","reflection":"Reflection question","meaning":"Tarot card meaning"},
 "ja":{"index":"タロットカード78枚の意味","back":"ホームに戻る","all":"全78枚","home":"ホーム","keywords":"キーワード","upright":"正位置の意味","reversed":"逆位置の意味","reflection":"振り返りの問い","meaning":"タロットカードの意味"},
 "ko":{"index":"타로 카드 78장의 의미","back":"홈으로","all":"78장 전체","home":"홈","keywords":"키워드","upright":"정방향 의미","reversed":"역방향 의미","reflection":"성찰 질문","meaning":"타로 카드 의미"},
 "es":{"index":"Significado de las 78 cartas del tarot","back":"Volver al inicio","all":"Las 78 cartas","home":"Inicio","keywords":"Palabras clave","upright":"Significado al derecho","reversed":"Significado invertido","reflection":"Pregunta para reflexionar","meaning":"Significado de la carta"},
 "fr":{"index":"Signification des 78 cartes de tarot","back":"Retour à l’accueil","all":"Les 78 cartes","home":"Accueil","keywords":"Mots-clés","upright":"Signification à l’endroit","reversed":"Signification à l’envers","reflection":"Question de réflexion","meaning":"Signification de la carte"},
 "de":{"index":"Bedeutung der 78 Tarotkarten","back":"Zur Startseite","all":"Alle 78 Karten","home":"Startseite","keywords":"Schlüsselwörter","upright":"Bedeutung aufrecht","reversed":"Bedeutung umgekehrt","reflection":"Reflexionsfrage","meaning":"Bedeutung der Tarotkarte"},
}
def _language_links(path:str)->str:
 return " ".join(f'<a href="{path}?lang={code}" hreflang="{code}">{code.upper()}</a>' for code in SUPPORTED_LANGS)
def _alternate_head(path:str)->str:
 return "".join(f'<link rel="alternate" hreflang="{code}" href="{SITE_URL}{path}?lang={code}">' for code in SUPPORTED_LANGS)+f'<link rel="alternate" hreflang="x-default" href="{SITE_URL}{path}?lang=zh">'

@app.get("/cards",response_class=HTMLResponse)
async def seo_cards(lang:str="zh"):
 lang=normalize_lang(lang);t=SEO_COPY[lang]
 items="".join(f'<li><a href="/cards/{html.escape(c["slug"])}?lang={lang}"><img loading="lazy" src="/assets/cards/{html.escape(c["slug"])}.webp" alt="{html.escape(c.get(f"name_{lang}") or c["name_en"])}"><span>{html.escape(c.get(f"name_{lang}") or c["name_en"])}</span></a></li>' for c in CARDS)
 description=f'{t["index"]}: {t["keywords"]}, {t["upright"]}, {t["reversed"]}, {t["reflection"]}.'
 head=_head(f'{t["index"]} | Arcana Daily',description,f"{SITE_URL}/cards?lang={lang}")+_alternate_head("/cards")
 body=f'<nav><a href="/">← {t["back"]}</a></nav><p>{_language_links("/cards")}</p><h1>{t["index"]}</h1><p>{description}</p><ul class="card-list">{items}</ul>'
 return _page(head,body,lang)

@app.get("/cards/{slug}",response_class=HTMLResponse)
async def seo(slug:str,lang:str="zh"):
 c=BY_SLUG.get(slug)
 if not c:raise HTTPException(404,"card not found")
 lang=normalize_lang(lang);t=SEO_COPY[lang];name=c.get(f"name_{lang}") or c["name_en"]
 keywords=c.get(f"keywords_{lang}") or c["keywords_en"];upright=c.get(f"upright_{lang}") or c["upright_en"];reversed=c.get(f"reversed_{lang}") or c["reversed_en"];reflection=c.get(f"reflection_{lang}") or c.get("reflection_en","")
 image=f"{SITE_URL}/assets/cards/{slug}.webp";canonical=f"{SITE_URL}/cards/{slug}?lang={lang}"
 description=f'{name} — {t["meaning"]}: {t["keywords"]} {", ".join(keywords[:2])}; {t["upright"]}, {t["reversed"]}.'
 head=_head(f'{name} — {t["meaning"]} | Arcana Daily',description,canonical,image)+_alternate_head(f"/cards/{slug}")
 body=f'''<nav><a href="/cards?lang={lang}">← {t["all"]}</a> · <a href="/">{t["home"]}</a></nav><p>{_language_links(f"/cards/{slug}")}</p><h1>{html.escape(name)}</h1><div class="card-detail"><img src="/assets/cards/{slug}.webp" alt="{html.escape(name)}"><article><h2>{t["keywords"]}</h2><p class="keywords">{html.escape(", ".join(keywords))}</p><h2>{t["upright"]}</h2><p>{html.escape(upright)}</p><h2>{t["reversed"]}</h2><p>{html.escape(reversed)}</p><h2>{t["reflection"]}</h2><p>{html.escape(reflection)}</p></article></div>'''
 return _page(head,body,lang)

@app.get("/sitemap.xml")
async def sitemap():
 static_paths=["/","/connect","/privacy","/terms"]
 urls="".join(f"<url><loc>{SITE_URL}{path}</loc><lastmod>2026-12-01</lastmod></url>" for path in static_paths)
 for path in ["/cards"]+[f'/cards/{c["slug"]}' for c in CARDS]:
  alternates="".join(f'<xhtml:link rel="alternate" hreflang="{lang}" href="{SITE_URL}{path}?lang={lang}"/>' for lang in SUPPORTED_LANGS)
  alternates+=f'<xhtml:link rel="alternate" hreflang="x-default" href="{SITE_URL}{path}?lang=zh"/>'
  for lang in SUPPORTED_LANGS:urls+=f"<url><loc>{SITE_URL}{path}?lang={lang}</loc><lastmod>2026-12-01</lastmod>{alternates}</url>"
 xml=f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">{urls}</urlset>'
 return Response(xml,media_type="application/xml")

@app.get("/robots.txt",response_class=PlainTextResponse)
async def robots():return f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}/sitemap.xml\n"

@app.get("/{path:path}")
async def spa(path:str):
 p=DIST/path
 if p.is_file():return FileResponse(p)
 index=DIST/"index.html"
 if index.exists():return FileResponse(index)
 raise HTTPException(404,"frontend not built")
