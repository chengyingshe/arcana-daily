from __future__ import annotations
import asyncio, hashlib, html, json, os, re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text
from app.config import settings
from app.i18n import HTML_LANGS, SUPPORTED_LANGS, normalize_lang
from app.web_language import web_language
from app.web_seo import CHROME_STYLE, LABELS, metadata, page_metadata, chrome, pricing_body, rarity_badge
from app.web_legal import legal_body
from app.web_odds import odds_body
from app.database import Base, async_session_factory, engine
from app.models import Card, HiddenCard
from app.routers import admin, analytics, auth, billing, credits, oauth, redeem, ledger
from app.services.auth_service import backfill_signup_credits, seed_admin
from app.services.ledger_service import compute_merkle_root
from app.tarot_api import CARDS, BY_SLUG, DATA, router as tarot_router

ROOT=Path(__file__).parents[1]; DIST=ROOT/"frontend/dist"
SITE_URL="https://tarot.maxime-she.site"
SEO_STYLE="""*{box-sizing:border-box}html{scroll-padding-top:80px}body{margin:0;background:#050817;color:#eee;font-family:system-ui,-apple-system,sans-serif;line-height:1.7;overflow-x:hidden}main{max-width:1000px;margin:48px auto;padding:24px}a{color:#e6c36a;min-height:40px}h1,h2{font-family:Georgia,serif;color:#f7e7b1;scroll-margin-top:80px}.card-detail{display:grid;grid-template-columns:minmax(220px,300px) minmax(0,1fr);gap:36px;align-items:start}.card-detail img{width:100%;height:auto;border:1px solid #9f7b35;border-radius:12px}.keywords{color:#e6c36a;overflow-wrap:anywhere}.card-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:18px;padding:0;list-style:none}.card-list a{display:block;border:1px solid #3b3158;border-radius:8px;text-decoration:none;background:#0b1027;overflow:hidden}.card-list img{display:block;width:100%;height:auto;aspect-ratio:2/3;object-fit:cover;background:#151e42}.card-list span{display:grid;place-items:center;min-height:48px;padding:6px;text-align:center}@media(max-width:650px){main{width:100%;margin:20px auto;padding:16px}h1{font-size:34px;line-height:1.15}.card-detail{grid-template-columns:1fr}.card-detail img{max-width:280px;margin:auto}.card-list{grid-template-columns:repeat(3,minmax(0,1fr));gap:9px}.card-list span{font-size:13px}.keywords{white-space:normal}}"""

def _head(title, description, path, lang, image=None, structured=None):
 return '<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'+metadata(title,description,path,lang,image,structured)+f'<style>{SEO_STYLE}{CHROME_STYLE}</style>'

def _page(head,body,lang="en",path="/"):
 index=DIST/"index.html"
 assets=""
 if index.is_file():
  built=index.read_text(encoding="utf-8")
  assets="".join(re.findall(r'<link\b[^>]*rel="stylesheet"[^>]*>',built,re.I))
  assets+="".join(re.findall(r'<script\b[^>]*type="module"[^>]*src="/assets/[^"<>]+"[^>]*></script>',built,re.I))
 if assets:
  head=re.sub(r'<style>(.*?)</style>',lambda m:'<style>@layer ssr-fallback{'+m[1]+'}</style>',head,flags=re.S)
 return f'<!doctype html><html lang="{HTML_LANGS[lang]}"><head>{head}{assets}</head><body><div id="root" data-ssr-page>{chrome(body,path,lang)}</div></body></html>'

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
 billing.log_billing_configuration()
 async with engine.begin() as conn:
  await conn.run_sync(Base.metadata.create_all)
  for column in ("utm_source", "utm_medium", "utm_campaign"):
   await conn.execute(text(f"ALTER TABLE page_visits ADD COLUMN IF NOT EXISTS {column} VARCHAR(120) NOT NULL DEFAULT ''"))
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
app=FastAPI(title=settings.APP_NAME,version="2.10.1",lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=settings.CORS_ORIGINS,allow_credentials=True,allow_methods=["*"],allow_headers=["*"])
app.include_router(auth.router,prefix="/api/v1");app.include_router(oauth.router,prefix="/api/v1");app.include_router(admin.router,prefix="/api/v1");app.include_router(analytics.router,prefix="/api/v1");app.include_router(redeem.router,prefix="/api/v1");app.include_router(billing.router,prefix="/api/v1");app.include_router(credits.router);app.include_router(ledger.router);app.include_router(tarot_router)
@app.middleware("http")
async def response_cache_policy(request:Request, call_next):
 response=await call_next(request)
 # Cloudflare does not key HTML on Accept-Language: Vary alone is insufficient.
 if response.headers.get("content-type", "").startswith("text/html"):
  response.headers["Cache-Control"]="private, no-cache"
  vary=response.headers.get("Vary", "")
  if "accept-language" not in {v.strip().lower() for v in vary.split(",")}:
   response.headers["Vary"]=", ".join(filter(None,[vary,"Accept-Language"]))
 elif request.url.path=="/openapi.json":
  response.headers["Cache-Control"]="no-cache"
 elif request.url.path.startswith("/assets/") and response.status_code==200:
  response.headers["Cache-Control"]="public, max-age=31536000, immutable"
 return response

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
app.mount("/assets/brand",StaticFiles(directory=ROOT/"assets/brand"),name="brand")
app.mount("/assets/daycards",StaticFiles(directory=DATA/"daycards"),name="daycards")
(DATA/"discovered").mkdir(parents=True,exist_ok=True);(DATA/"hidden").mkdir(parents=True,exist_ok=True)
app.mount("/assets/discovered",StaticFiles(directory=DATA/"discovered"),name="discovered")
app.mount("/assets/hidden",StaticFiles(directory=DATA/"hidden"),name="hidden")
@app.get("/skill/tarot-day-card/SKILL.md")
async def agent_skill():return FileResponse(ROOT/"skill/tarot-day-card/SKILL.md",media_type="text/markdown; charset=utf-8")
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
@app.get("/cards",response_class=HTMLResponse)
async def seo_cards(request:Request,lang:str|None=None):
 lang=web_language(lang,request.headers.get("accept-language", ""));t=SEO_COPY[lang]
 items="".join(f'<li><a href="/cards/{html.escape(c["slug"])}?lang={lang}"><img width="720" height="1080" loading="{"eager" if i < 3 else "lazy"}" fetchpriority="{"high" if i == 0 else "auto"}" decoding="async" src="/assets/cards/{html.escape(c["slug"])}.webp" alt="{html.escape(c.get(f"name_{lang}") or c["name_en"])}"><span>{html.escape(c.get(f"name_{lang}") or c["name_en"])}</span>{rarity_badge(c.get("rarity"),lang)}</a></li>' for i,c in enumerate(CARDS))
 description=f'{t["index"]}: {t["keywords"]}, {t["upright"]}, {t["reversed"]}, {t["reflection"]}.'
 head=_head(f'{t["index"]} | Arcana Daily',description,"/cards",lang)
 body=f'<h1>{t["index"]}</h1><p>{description}</p><ul class="card-list cardgrid">{items}</ul>'
 return HTMLResponse(_page(head,body,lang,"/cards"),headers={"Vary":"Accept-Language"})

@app.get("/cards/{slug}",response_class=HTMLResponse)
async def seo(slug:str,request:Request,lang:str|None=None):
 c=BY_SLUG.get(slug)
 if not c:return not_found(web_language(lang,request.headers.get("accept-language", "")))
 lang=web_language(lang,request.headers.get("accept-language", ""));t=SEO_COPY[lang];name=c.get(f"name_{lang}") or c["name_en"]
 keywords=c.get(f"keywords_{lang}") or c["keywords_en"];upright=c.get(f"upright_{lang}") or c["upright_en"];reversed=c.get(f"reversed_{lang}") or c["reversed_en"];reflection=c.get(f"reflection_{lang}") or c.get("reflection_en","")
 image=f"{SITE_URL}/assets/cards/{slug}.webp";canonical=f"{SITE_URL}/cards/{slug}?lang={lang}"
 description=f'{name} — {t["meaning"]}: {t["keywords"]} {", ".join(keywords[:2])}; {t["upright"]}, {t["reversed"]}.'
 structured={"@context":"https://schema.org","@type":"CreativeWork","name":name,"description":description,"image":image,"inLanguage":lang,"url":canonical}
 head=_head(f'{name} — {t["meaning"]} | Arcana Daily',description,f"/cards/{slug}",lang,image,structured)
 body=f'''<nav><a href="/cards?lang={lang}">← {t["all"]}</a> · <a href="/?lang={lang}">{t["home"]}</a></nav><h1>{html.escape(name)}</h1><p>{rarity_badge(c.get("rarity"),lang)}</p><p id="ownership">{LABELS[lang][10]}</p><a class="cta" href="/?lang={lang}#daily-entry">{LABELS[lang][9]}</a><div class="card-detail"><div class="detail-art"><div class="reveal-card"><div class="flip-inner"><img class="flip-back" src="/assets/cards/card-back.webp" alt="" width="720" height="1080"><img class="flip-front" data-image-state="loading" width="720" height="1080" fetchpriority="high" src="/assets/cards/{slug}.webp" alt="{html.escape(name)}"></div></div><noscript><style>.detail-art .flip-inner{{transform:rotateY(180deg)}}</style></noscript></div><article><h2>{t["keywords"]}</h2><p class="keywords">{html.escape(", ".join(keywords))}</p><h2>{t["upright"]}</h2><p>{html.escape(upright)}</p><h2>{t["reversed"]}</h2><p>{html.escape(reversed)}</p><h2>{t["reflection"]}</h2><p>{html.escape(reflection)}</p></article></div>'''
 # Keep related art in the same stable, lazy-loaded catalog grid.
 related = [item for item in CARDS if item['slug'] != slug and
            (item.get('suit') == c['suit'] if c.get('suit') else item.get('rarity') == c.get('rarity'))][:4]
 if related:
  items = ''.join(f'<li><a href="/cards/{item["slug"]}?lang={lang}"><img loading="lazy" width="720" height="1080" src="/assets/cards/{item["slug"]}.webp" alt=""><span>{html.escape(item.get(f"name_{lang}") or item["name_en"])}</span></a></li>' for item in related)
  body += f'<ul class="card-list cardgrid" aria-label="{html.escape(t["all"])}">{items}</ul>'
 body += """<script>(()=>{const front=document.querySelector('.detail-art .flip-front');
 const reveal=()=>{if(front.dataset.imageState!=='loading')return;
 front.dataset.imageState=front.naturalWidth?'ready':'error';
 if(front.naturalWidth)requestAnimationFrame(()=>requestAnimationFrame(()=>front.closest('.flip-inner').classList.add('revealed')));
 };front.addEventListener('load',reveal);front.addEventListener('error',reveal);if(front.complete)reveal();})();</script>"""
 body += ownership_script(slug,lang)
 return HTMLResponse(_page(head,body,lang,f"/cards/{slug}"),headers={"Vary":"Accept-Language"})

def ownership_script(slug,lang):
 labels={"zh":["已拥有","未拥有"],"en":["Owned","Not owned"],"ja":["所持済み","未所持"],"ko":["보유 중","미보유"],"es":["En tu colección","Sin obtener"],"fr":["Possédée","Non possédée"],"de":["Im Besitz","Nicht im Besitz"]}[lang]
 # Authentication remains in the browser; neither tokens nor account data enter cached HTML.
 return '<script>(async()=>{try{const token=localStorage.access_token;if(!token)return;const r=await fetch("/api/me/collection/cards",{headers:{Authorization:"Bearer "+token}});if(!r.ok)return;const data=await r.json();const card=data.cards.find(c=>c.slug==='+json.dumps(slug)+');document.getElementById("ownership").textContent=(card&&card.owned)?'+json.dumps(labels[0])+':'+json.dumps(labels[1])+'}catch(e){}})()</script>'

SITE_CHROME_TODAY = ('今日塔罗', 'Today’s Tarot', '今日のタロット', '오늘의 타로', 'Tarot de hoy', 'Tarot du jour', 'Tarot des Tages')


@app.get('/today', response_class=HTMLResponse)
async def today(request: Request, lang: str | None = None):
 language = web_language(lang, request.headers.get('accept-language', ''))
 day = datetime.now(ZoneInfo('UTC')).date()
 deck = sorted(CARDS, key=lambda card: card['slug'])
 card = deck[int.from_bytes(hashlib.sha256(f'public-calendar-v1:{day}'.encode()).digest()[:8], 'big') % len(deck)]
 title = SITE_CHROME_TODAY[SUPPORTED_LANGS.index(language)]
 labels = SEO_COPY[language]
 name = html.escape(card.get(f'name_{language}') or card['name_en'])
 body = f'<h1>{title}</h1><time datetime="{day}">{day} UTC</time><h2><a href="/cards/{card["slug"]}?lang={language}">{name}</a></h2>'
 for key in ('upright', 'reversed'):
  body += f'<h3>{labels[key]}</h3><p>{html.escape(card.get(f"{key}_{language}") or card[f"{key}_en"])}</p>'
 head = _head(f'{title} | Arcana Daily', f'{title} — {name}', '/today', language)
 return HTMLResponse(_page(head, body, language, '/today'), headers={'Vary': 'Accept-Language'})


@app.get("/refund",response_class=HTMLResponse)
@app.get("/privacy",response_class=HTMLResponse)
@app.get("/terms",response_class=HTMLResponse)
async def legal(request:Request,lang:str|None=None):
 lang=web_language(lang,request.headers.get("accept-language",""));path=request.url.path
 head='<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'+page_metadata(path,lang)+f'<style>{SEO_STYLE}{CHROME_STYLE}</style>'
 return HTMLResponse(_page(head,legal_body(path.strip("/"),lang),lang,path),headers={"Vary":"Accept-Language"})

@app.get('/pricing', response_class=HTMLResponse)
@app.head('/pricing', include_in_schema=False)
async def pricing(request: Request, lang: str | None = None):
 language = web_language(lang, request.headers.get('accept-language', ''))
 head = ('<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
         + page_metadata('/pricing', language) + f'<style>{SEO_STYLE}{CHROME_STYLE}</style>')
 return HTMLResponse(_page(head, pricing_body(language), language, '/pricing'))


@app.get("/sitemap.xml")
async def sitemap():
 paths=["/","/cards","/odds","/leaderboard","/connect","/privacy","/terms","/pricing"]+[f'/cards/{c["slug"]}' for c in CARDS]
 # Files are the source of truth; never claim a fabricated future update date.
 updated=datetime.fromtimestamp(max(p.stat().st_mtime for p in [Path(__file__),ROOT/"app/web_seo.py",ROOT/"app/web_legal.py",ROOT/"data/cards.json"]),ZoneInfo("UTC")).date().isoformat()
 urls=[]
 for path in paths:
  alternates="".join(f'<xhtml:link rel="alternate" hreflang="{lang}" href="{SITE_URL}{path}?lang={lang}"/>' for lang in SUPPORTED_LANGS)
  alternates+=f'<xhtml:link rel="alternate" hreflang="x-default" href="{SITE_URL}{path}?lang=en"/>'
  for lang in SUPPORTED_LANGS:urls.append(f"<url><loc>{SITE_URL}{path}?lang={lang}</loc><lastmod>{updated}</lastmod>{alternates}</url>")
 xml='<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">'+''.join(urls)+'</urlset>'
 return Response(xml,media_type="application/xml")

@app.get("/robots.txt",response_class=PlainTextResponse)
async def robots():return f"User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api\nContent-Signal: search=yes, ai-input=yes, ai-train=no\nSitemap: {SITE_URL}/sitemap.xml\n"

NOT_FOUND_COPY = {
 'en': ('Page not found', 'This page may have moved or the address may be incorrect.'),
 'zh': ('页面未找到', '此页面可能已移动，或访问地址有误。'),
 'ja': ('ページが見つかりません', 'ページが移動したか、アドレスが間違っている可能性があります。'),
 'ko': ('페이지를 찾을 수 없습니다', '페이지가 이동했거나 주소가 잘못되었을 수 있습니다.'),
 'es': ('Página no encontrada', 'Es posible que la página se haya movido o que la dirección no sea correcta.'),
 'fr': ('Page introuvable', 'La page a peut-être été déplacée ou l’adresse est incorrecte.'),
 'de': ('Seite nicht gefunden', 'Die Seite wurde möglicherweise verschoben oder die Adresse ist falsch.'),
}


def not_found(lang):
 title, message = NOT_FOUND_COPY[lang]
 head = ('<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
         '<meta name="robots" content="noindex"><title>404 — ' + title + ' | Arcana Daily</title>'
         f'<style>{SEO_STYLE}{CHROME_STYLE}</style>')
 body = f'<div class="empty-state"><img src="/assets/cards/card-back.webp" width="80" height="120" alt=""><h1>404 — {title}</h1><p>{message}</p><a class="cta" href="/?lang={lang}">{SEO_COPY[lang]["back"]}</a></div>'
 # Do not reflect the unknown URL or emit canonical/alternate links for it.
 return HTMLResponse(_page(head, body, lang, "/404"), status_code=404)


@app.api_route("/collection", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/collection/", methods=["GET", "HEAD"], include_in_schema=False)
async def collection_alias(request: Request):
 # /mine is the existing personal collection and guest atlas, not the public card meanings catalog.
 query = '?' + request.url.query if request.url.query else ''
 return RedirectResponse('/mine' + query, status_code=301)


SPA_PATHS = {"/", "/login", "/billing/return", "/profile", "/mine", "/leaderboard",
             "/admin/login", "/admin", "/odds", "/connect", "/day", "/day-card", "/spread",
             "/auth/github/callback", "/auth/google/callback"}
PUBLIC_SPA_PATHS = {"/", "/odds", "/leaderboard", "/connect"}


@app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
async def spa(path: str, request: Request, lang: str | None = None):
 p = (DIST / path).resolve()
 if p.is_relative_to(DIST.resolve()) and p.is_file() and p.suffix != '.html':
  return FileResponse(p)
 public_path = '/' + path
 normalized = public_path.rstrip('/') or '/'
 known = normalized in SPA_PATHS or re.fullmatch(r'/verify/[0-9]+', normalized)
 if known and normalized != public_path:
  query = '?' + request.url.query if request.url.query else ''
  return RedirectResponse(normalized + query, status_code=308)
 language = web_language(lang, request.headers.get('accept-language', ''))
 if not known:
  if path.partition('/')[0] in {'api', 'assets', 'downloads', 'skill'}:
   raise HTTPException(404, 'Not found')
  return not_found(language)
 index = DIST / 'index.html'
 if not index.exists():
  return not_found(language)
 document = index.read_text(encoding='utf-8')
 document = re.sub(r'<html[^>]*>', f'<html lang="{HTML_LANGS[language]}">', document, count=1, flags=re.I)
 document = re.sub(r'<title>.*?</title>|<meta\b(?=[^>]*(?:name=["\'](?:description|twitter:[^"\']+)["\']|property=["\']og:[^"\']+["\']))[^>]*>|<link\b(?=[^>]*rel=["\'](?:canonical|alternate)["\'])[^>]*>', '', document, flags=re.I|re.S)
 if public_path == '/':
  document = document.replace('<div id="root"></div>', f'<div id="root">{chrome("", public_path, language)}</div>', 1)
 elif public_path == '/odds':
  document = document.replace('<div id="root"></div>', f'<div id="root">{chrome(odds_body(language), public_path, language, body_has_main=True)}</div>', 1)
 extra = page_metadata(public_path, language)
 if public_path not in PUBLIC_SPA_PATHS:
  extra += '<meta name="robots" content="noindex, nofollow">'
 document = document.replace('</head>', extra + '</head>')
 return HTMLResponse(document)
