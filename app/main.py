from __future__ import annotations
import asyncio, html, json, os, re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text
from app.config import settings
from app.i18n import HTML_LANGS, SUPPORTED_LANGS, normalize_lang
from app.web_language import web_language
from app.web_errors import error_payload
from app.web_fallback import html_failure
from app.web_images import resilient_image
from app.web_compression import PublicAssetCompression
from app.web_seo import CHROME_STYLE, LABELS, metadata, page_metadata, page_copy, chrome, jsonld, rarity_badge, card_description, home_body, robots_body, content_lastmod, pricing_copy, pricing_body
from app.web_legal import legal_body
from app.web_public import PUBLIC_PATHS, public_page, faq_schema, archive_dates, llms_text, card_article
from app.database import Base, async_session_factory, engine
from app.models import Card, HiddenCard
from app.routers import admin, analytics, auth, billing, credits, oauth, redeem, ledger
from app.services.auth_service import backfill_signup_credits, seed_admin
from app.services.ledger_service import compute_merkle_root
from app.tarot_api import CARDS, BY_SLUG, DATA, router as tarot_router

ROOT=Path(__file__).parents[1]; DIST=ROOT/"frontend/dist"
SITE_URL="https://tarot.maxime-she.site"
SEO_STYLE="""*{box-sizing:border-box}html{scroll-padding-top:80px}body{margin:0;background:#050817;color:#eee;font-family:system-ui,-apple-system,sans-serif;line-height:1.7;overflow-x:hidden}main{max-width:1000px;margin:48px auto;padding:24px}a{color:#e6c36a;min-height:40px}h1,h2{font-family:Georgia,serif;color:#f7e7b1;scroll-margin-top:80px}.card-detail{display:grid;grid-template-columns:minmax(220px,300px) minmax(0,1fr);gap:36px;align-items:start}.card-detail img,.card-detail object{width:100%;height:auto;border:1px solid #9f7b35;border-radius:12px}.keywords{color:#e6c36a;overflow-wrap:anywhere}.card-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:18px;padding:0;list-style:none}.card-list a{display:block;border:1px solid #3b3158;border-radius:8px;text-decoration:none;background:#0b1027;overflow:hidden}.card-list img,.card-list object{display:block;width:100%;height:auto;aspect-ratio:2/3;object-fit:cover;background:#151e42}.card-list span{display:grid;place-items:center;min-height:48px;padding:6px;text-align:center}@media(max-width:650px){main{width:100%;margin:20px auto;padding:16px}h1{font-size:34px;line-height:1.15}.card-detail{grid-template-columns:1fr}.card-detail img,.card-detail object{max-width:280px;margin:auto}.card-list{grid-template-columns:repeat(3,minmax(0,1fr));gap:9px}.card-list span{font-size:13px}.keywords{white-space:normal}}"""

def _head(title, description, path, lang, image=None, structured=None):
 return '<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'+metadata(title,description,path,lang,image,structured)+f'<style id="ssr-fallback-style">{SEO_STYLE}{CHROME_STYLE} body > #seo-content{{max-width:1000px;margin:24px auto;padding:24px}} #seo-content nav{{flex-wrap:wrap}} #seo-content nav a{{min-width:0;overflow-wrap:anywhere}} .table-scroll{{overflow-x:auto}} th,td{{padding:12px;text-align:start;vertical-align:top}} table{{border-collapse:collapse;width:100%}} th{{border-bottom:1px solid #b59650}} td{{border-bottom:1px solid #ffffff18}}</style>'

def _page(head,body,lang="en",path="/"):
 # React replaces this readable root only once its application assets load.
 assets = ""
 index = DIST/"index.html"
 if index.exists():
  assets = "".join(re.findall(r'<script\b[^>]*src=[^>]+></script>|<link\b[^>]*(?:rel="stylesheet"|rel="modulepreload")[^>]*>',index.read_text(),re.I))
 return f'<!doctype html><html lang="{HTML_LANGS[lang]}"><head>{head}{assets}</head><body><div id="root">{chrome(body,path,lang)}</div></body></html>'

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
  await conn.execute(text("ALTER TABLE readings ADD COLUMN IF NOT EXISTS lang VARCHAR(8)"))
  await conn.execute(text("ALTER TABLE readings ADD COLUMN IF NOT EXISTS local_date DATE"))
  await conn.execute(text("ALTER TABLE day_cards ADD COLUMN IF NOT EXISTS name_local VARCHAR(120)"))
  await conn.execute(text("ALTER TABLE day_cards ADD COLUMN IF NOT EXISTS lang VARCHAR(8) DEFAULT 'en'"))
  await conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS plan VARCHAR(20) NOT NULL DEFAULT 'free'"))
  await conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS email_verified BOOLEAN NOT NULL DEFAULT FALSE"))
  await conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS leaderboard_public BOOLEAN NOT NULL DEFAULT TRUE"))
  await conn.execute(text("ALTER TABLE stardust_ledger ADD COLUMN IF NOT EXISTS kind VARCHAR(32)"))
  await conn.execute(text("ALTER TABLE stardust_ledger ADD COLUMN IF NOT EXISTS idempotency_key VARCHAR(120)"))
  await conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_stardust_user_idempotency ON stardust_ledger(user_id,idempotency_key) WHERE idempotency_key IS NOT NULL"))
  await conn.execute(text("ALTER TABLE daily_draws ADD COLUMN IF NOT EXISTS odds_table VARCHAR(16) NOT NULL DEFAULT 'free-v1'"))
  await conn.execute(text("ALTER TABLE day_cards ADD COLUMN IF NOT EXISTS odds_table VARCHAR(16) NOT NULL DEFAULT 'free-v1'"))
  await conn.execute(text("ALTER TABLE day_cards ADD COLUMN IF NOT EXISTS rarity VARCHAR(16)"))
  await conn.execute(text("ALTER TABLE day_cards ADD COLUMN IF NOT EXISTS ledger_serial INTEGER"))
  await conn.execute(text("ALTER TABLE day_cards ADD COLUMN IF NOT EXISTS ledger_hash VARCHAR(64)"))
  # Stripe billing columns (provider switch; empty until Stripe is enabled).
  await conn.execute(text("ALTER TABLE subscriptions ADD COLUMN IF NOT EXISTS stripe_customer_id VARCHAR(100)"))
  await conn.execute(text("ALTER TABLE subscriptions ADD COLUMN IF NOT EXISTS stripe_subscription_id VARCHAR(100)"))
  await conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_subscriptions_stripe_subscription ON subscriptions(stripe_subscription_id) WHERE stripe_subscription_id IS NOT NULL"))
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
app=FastAPI(title=settings.APP_NAME,version="2.11.0",lifespan=lifespan)
app.add_middleware(PublicAssetCompression)
app.add_middleware(CORSMiddleware,allow_origins=settings.CORS_ORIGINS,allow_credentials=True,allow_methods=["*"],allow_headers=["*"])
app.include_router(auth.router,prefix="/api/v1");app.include_router(oauth.router,prefix="/api/v1");app.include_router(admin.router,prefix="/api/v1");app.include_router(analytics.router,prefix="/api/v1");app.include_router(redeem.router,prefix="/api/v1");app.include_router(billing.router,prefix="/api/v1");app.include_router(credits.router);app.include_router(ledger.router);app.include_router(tarot_router)
def is_html_document(request:Request):
 # Classify by the matched endpoint, not Accept (API clients may request HTML).
 # The SPA catch-all also serves files and unknown API paths: exclude those.
 path=request.url.path
 if request.method not in ("GET","HEAD") or path in ("/api","/assets") or path.startswith(("/api/","/assets/")):
  return False
 endpoint=request.scope.get("endpoint")
 if endpoint is spa:
  return not Path(path).suffix
 return endpoint in (legal,public_article,seo_cards,seo,pricing)

@app.middleware("http")
async def response_cache_policy(request:Request, call_next):
 try:
  response=await call_next(request)
 except Exception:
  if not is_html_document(request):raise
  response=html_failure(request)
 # Cloudflare does not key HTML on Accept-Language: Vary alone is insufficient.
 if response.headers.get("content-type", "").startswith("text/html"):
  response.headers["Cache-Control"]="private, no-cache"
  vary=response.headers.get("Vary", "")
  response.headers["Vary"]=", ".join(dict.fromkeys([v.strip() for v in vary.split(",") if v.strip()]+["Accept-Language","Cookie"]))
 elif request.url.path=="/openapi.json":
  response.headers["Cache-Control"]="no-cache"
 elif request.url.path.startswith("/assets/") and response.status_code==200:
  response.headers["Cache-Control"]="public, max-age=31536000, immutable"
 return response

@app.exception_handler(HTTPException)
async def http_error(req:Request,exc:HTTPException):
 if exc.status_code>=500 and is_html_document(req):
  return html_failure(req)
 # Preserve the payment/webhook wire contract unchanged.
 if req.url.path.startswith("/api/v1/billing/"):
  return JSONResponse(exc.detail if isinstance(exc.detail,dict) else {"error":exc.detail},status_code=exc.status_code,headers=exc.headers)
 return JSONResponse(error_payload(exc.detail,exc.status_code),status_code=exc.status_code,headers=exc.headers)
@app.exception_handler(RequestValidationError)
async def validation_error(req:Request,exc:RequestValidationError):
 if req.url.path.startswith("/api/v1/billing/"):
  return await request_validation_exception_handler(req,exc)
 # Do not expose submitted credentials or untranslated validator messages.
 return JSONResponse({"error":"validation_error","code":"validation_error"},status_code=422)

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
# Keep the no-script catalog readable while reserving the same grid and
# control rows that the client replaces. Match the catalog dictionary keys.
_CATALOG_COPY = {
 'navMeanings': ['牌义', 'Meanings', 'カードの意味', '카드 의미', 'Significados', 'Significations', 'Kartenbedeutungen'],
 'allRarities': ['全部稀有度', 'All rarities', 'すべてのレア度', '모든 희귀도', 'Todas las rarezas', 'Toutes les raretés', 'Alle Seltenheiten'],
 'rarity_common': ['普通', 'Common', 'コモン', '일반', 'Común', 'Commune', 'Gewöhnlich'],
 'rarity_uncommon': ['精良', 'Uncommon', 'アンコモン', '고급', 'Poco común', 'Peu commune', 'Ungewöhnlich'],
 'rarity_rare': ['稀有', 'Rare', 'レア', '희귀', 'Rara', 'Rare', 'Selten'],
 'rarity_epic': ['史诗', 'Epic', 'エピック', '영웅', 'Épica', 'Épique', 'Episch'],
 'rarity_legendary': ['传说', 'Legendary', 'レジェンダリー', '전설', 'Legendaria', 'Légendaire', 'Legendär'],
 'rarity_hidden': ['隐藏', 'Hidden', '隠し', '숨김', 'Oculta', 'Cachée', 'Verborgen'],
 'concepts': ['每张牌都有稀有度，越稀有越难抽到。重复牌转化为星尘，可强化下一抽。连续抽牌必出稀有与史诗，进度叫命运值。问题主题让契合的牌更容易出现。', 'Every card has a rarity; rarer cards are harder to draw. Duplicates become Stardust to boost a future draw. Consecutive draws guarantee Rare and Epic cards; progress is called Fate. Your question’s themes favor matching cards.', 'カードにはレア度があり、希少なほど出にくくなります。重複は次の抽選を強化するスターダストに。連続抽選でレアとエピックを保証し、進捗は運命値です。質問のテーマに合うカードが出やすくなります。', '모든 카드에는 희귀도가 있으며 희귀할수록 뽑기 어렵습니다. 중복은 다음 뽑기를 강화하는 스타더스트가 됩니다. 연속 뽑기는 희귀와 영웅 카드를 보장하며 진행도는 운명 수치입니다. 질문 주제와 맞는 카드가 더 잘 나옵니다.', 'Cada carta tiene rareza; las raras cuestan más de obtener. Los duplicados dan polvo estelar para reforzar una tirada. Las tiradas consecutivas garantizan cartas raras y épicas; el progreso se llama Destino. Tus temas favorecen cartas afines.', 'Chaque carte a une rareté ; les plus rares sont plus difficiles à tirer. Les doublons donnent de la poussière pour renforcer un tirage. Les tirages consécutifs garantissent des cartes rares et épiques ; leur progression est le Destin. Vos thèmes favorisent les cartes correspondantes.', 'Jede Karte hat eine Seltenheit; seltenere Karten sind schwerer zu ziehen. Duplikate geben Sternenstaub für Verstärkungen. Fortlaufende Ziehungen garantieren seltene und epische Karten; der Fortschritt heißt Schicksalswert. Deine Themen begünstigen passende Karten.'],
 'searchCards': ['搜索牌名或关键词', 'Search names or keywords', '名前やキーワードで検索', '이름 또는 키워드 검색', 'Buscar nombres o palabras clave', 'Rechercher un nom ou mot-clé', 'Namen oder Stichwörter suchen'],
 'majorArcana': ['大阿卡纳', 'Major Arcana', '大アルカナ', '메이저 아르카나', 'Arcanos mayores', 'Arcanes majeurs', 'Große Arkana'],
 'minorArcana': ['小阿卡纳', 'Minor Arcana', '小アルカナ', '마이너 아르카나', 'Arcanos menores', 'Arcanes mineurs', 'Kleine Arkana'],
 'allCards': ['全部牌', 'All cards', 'すべてのカード', '모든 카드', 'Todas las cartas', 'Toutes les cartes', 'Alle Karten'],
 'owned': ['已收藏', 'Collected', '収集済み', '수집됨', 'En tu colección', 'Collectionnée', 'Gesammelt'],
 'cardsEyebrow': ['七十八种视角', 'SEVENTY-EIGHT PERSPECTIVES', '78の視点', '일흔여덟 가지 관점', 'SETENTA Y OCHO PERSPECTIVAS', 'SOIXANTE-DIX-HUIT PERSPECTIVES', 'ACHTUNDSIEBZIG PERSPEKTIVEN'],
}

_CATALOG_COPY.update({
 'refundPolicy': ['退款与取消政策', 'Refund & Cancellation Policy', '返金・キャンセルポリシー', '환불 및 취소 정책', 'Política de reembolso y cancelación', 'Politique de remboursement et d’annulation', 'Rückerstattungs- und Stornierungsrichtlinie'],
 'logoSub': ['每日一牌', 'Daily Tarot', 'デイリータロット', '데일리 타로', 'Tarot diario', 'Tarot quotidien', 'Tägliches Tarot'],
 'navMine': ['我的塔罗', 'My Tarot', '私のタロット', '나의 타로', 'Mi tarot', 'Mon tarot', 'Mein Tarot'],
 'signIn': ['登录 / 注册', 'Sign in / Register', 'ログイン / 登録', '로그인 / 가입', 'Iniciar sesión / Registrarse', 'Connexion / Inscription', 'Anmelden / Registrieren'],
 'menu': ['展开导航', 'Open navigation', 'ナビゲーションを開く', '탐색 열기', 'Abrir navegación', 'Ouvrir la navigation', 'Navigation öffnen'],
 'footer': ['仅供娱乐与自我反思，并非预测。18+。', 'For entertainment and self-reflection only, not prediction. 18+.', '娯楽と自己内省のみを目的とし、予言ではありません。18歳以上。', '오락과 자기 성찰용이며 예측이 아닙니다. 만 18세 이상.', 'Solo para entretenimiento y reflexión personal; no es una predicción. 18+.', 'Réservé au divertissement et à l’introspection, sans prédiction. 18+.', 'Nur zur Unterhaltung und Selbstreflexion, keine Vorhersage. Ab 18.'],
 'privacy': ['隐私', 'Privacy', 'プライバシー', '개인정보', 'Privacidad', 'Confidentialité', 'Datenschutz'],
 'terms': ['条款', 'Terms', '利用規約', '약관', 'Términos', 'Conditions', 'Bedingungen'],
 'draw': ['抽今日牌', 'Draw today’s card', '今日のカードを引く', '오늘의 카드 뽑기', 'Sacar la carta de hoy', 'Tirer la carte du jour', 'Heutige Karte ziehen'],
 'navOdds': ['概率公示', 'Odds', '確率の開示', '확률 공개', 'Probabilidades', 'Probabilités', 'Wahrscheinlichkeiten'],
 'navLeaderboard': ['排行榜', 'Leaderboard', 'ランキング', '리더보드', 'Clasificación', 'Classement', 'Rangliste'],
 'contact': ['联系', 'Contact', 'お問い合わせ', '연락처', 'Contacto', 'Contact', 'Kontakt'],
 'language': ['语言', 'Language', '言語', '언어', 'Idioma', 'Langue', 'Sprache'],
 'obtainHint': ['通过抽牌发现它', 'Discover through a draw', 'カードを引いて出会う', '뽑기로 만나보세요', 'Descúbrela en una tirada', 'Découvrez-la lors d’un tirage', 'Entdecke sie beim Ziehen'],
})
_CATALOG_RARITIES = ('common','uncommon','rare','epic','legendary','hidden')

_SITE_CHROME = json.loads((ROOT / "frontend/src/site-chrome.json").read_text())

def _stable_public_chrome(document, lang, path):
 i = SUPPORTED_LANGS.index(lang)
 def tr(key): return html.escape(_SITE_CHROME['copy'][key][i], quote=True)
 active = '/' if path in ('/day','/day-card','/spread','/today') or path.startswith('/today/') else '/cards' if path.startswith('/cards/') or path == '/collection' else path
 nav = ''.join(f'<a class="site-nav-link" href="{url}?lang={lang}"'+(' aria-current="page"' if url==active else '')+f'>{tr(key)}</a>' for url,key in _SITE_CHROME['links'])
 names = _SITE_CHROME['languages']
 links = ''.join(f'<li><a href="?lang={code}"'+(' aria-current="true"' if code==lang else '')+f' onclick="localStorage.lang=&quot;{code}&quot;;document.cookie=&quot;lang={code}; Path=/; Max-Age=31536000; SameSite=Lax&quot;">{html.escape(names[code])}</a></li>' for code in SUPPORTED_LANGS)
 brand = f'<a class="logo" href="/?lang={lang}"><span>✦</span><b>Arcana Daily</b><small>{tr("logoSub")}</small></a>'
 opener = f'<button class="menu-toggle" type="button" aria-label="{tr("menu")}" aria-expanded="false" onclick="let open=this.nextElementSibling.classList.toggle(&quot;open&quot;);this.setAttribute(&quot;aria-expanded&quot;,open)">☰</button>'
 selector = f'<details class="site-language"><summary aria-label="{tr("language")}">{html.escape(names[lang])}</summary><ul>{links}</ul></details>'
 options = "".join(f'<option value="{code}"'+(" selected" if code==lang else "")+f'>{html.escape(names[code])}</option>' for code in SUPPORTED_LANGS)
 selector += f'<noscript><form method="get"><label>{tr("language")} <select name="lang">{options}</select></label><button type="submit">OK</button></form></noscript>'
 upgrade = f'<div class="billing-nav-slot"><a class="nav-upgrade" href="/login?lang={lang}&amp;next=%2Fprofile%23plan">{tr("upgradePro")}</a></div>'
 header = f'<header>{brand}{opener}<nav>{nav}{upgrade}{selector}<div class="auth-slot"><a class="button small" href="/login?lang={lang}">{tr("signIn")}</a></div></nav></header>'
 footer = f'<footer><span>{tr("footer")}</span><span> · <a href="/odds?lang={lang}">{tr("navOdds")}</a> · <a href="/pricing?lang={lang}">{html.escape(pricing_copy(lang)["title"])}</a> · <a href="/privacy?lang={lang}">{tr("privacy")}</a> · <a href="/terms?lang={lang}">{tr("terms")}</a> · <a href="/refund?lang={lang}">{tr("refundPolicy")}</a> · <a href="mailto:maximeshe@163.com">{tr("contact")}</a></span></footer>'
 icons = ('m3 10 9-7 9 7v10H3z M9 20v-6h6v6', 'M5 7h13v14H5z M8 3h13v14', 'M3 20v-6h5v6 M10 20V9h5v11 M17 20V4h4v16', 'M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0 M4 21a8 8 0 0 1 16 0')
 profile = ('个人信息', 'Profile', 'プロフィール', '프로필', 'Perfil', 'Profil', 'Profil')
 tabs = []
 for (url, label), icon in zip((('/',tr('navHome')),('/mine',tr('navMine')),('/leaderboard',tr('navLeaderboard')),('/profile',profile[i])),icons):
  current = ' aria-current="page" class="active"' if url == active else ''
  svg = f'<svg class="line-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><path d="{icon}"/></svg>'
  tabs.append(f'<a href="{url}?lang={lang}"{current}>{svg}<span>{label}</span></a>')
 bottom = f'<nav class="bottom-nav" aria-label="{tr("menu")}">{"".join(tabs)}</nav>'
 # The loaded application CSS owns geometry. Emergency inline CSS is used
 # only when the built stylesheet is absent from the document.
 document = re.sub(r'<header>.*?</header>',lambda _:header,document,count=1,flags=re.S)
 if re.search(r'<link\b[^>]+rel="stylesheet"', document):
  document = re.sub(r'(<style id="ssr-fallback-style">)(.*?)(</style>)',
   lambda m: m[1]+'@layer ssr-fallback{'+m[2]+'}'+m[3],document,count=1,flags=re.S)
 return re.sub(r'<footer>.*?</footer>',lambda _:bottom+footer,document,count=1,flags=re.S)

def _catalog_html(lang):
 i = list(SUPPORTED_LANGS).index(lang)
 def copy(key): return html.escape(_CATALOG_COPY[key][i], quote=True)
 items = []
 for card in CARDS:
  slug = html.escape(card['slug'], quote=True)
  name = html.escape(card.get('name_'+lang) or card['name_en'])
  rarity = card.get('rarity') or 'common'
  keywords = html.escape(' · '.join(card.get('keywords_'+lang) or card['keywords_en']))
  image = resilient_image('/assets/cards/'+card['slug']+'.webp', card.get('name_'+lang) or card['name_en'], lang=lang)
  items.append(f'<a class="catalog-card rarity-{rarity}" href="/cards/{slug}?lang={lang}">{image}<h3>{name}</h3><span class="rarity {rarity}">{copy("rarity_"+rarity)}</span><small class="owned-badge" style="visibility:hidden">{copy("owned")}</small><p>{keywords}</p></a>')
 rarities = ''.join(f'<button type="button" class="rarity {r}" disabled>{copy("rarity_"+r)}</button>' for r in _CATALOG_RARITIES)
 arcana = ''.join(f'<button type="button" disabled>{copy(key)}</button>' for key in ('allCards','majorArcana','minorArcana'))
 return (f'<p class="eyebrow">{copy("cardsEyebrow")}</p><h1>{copy("navMeanings")}</h1><p class="concepts">{copy("concepts")}</p>'
   f'<section class="catalog-filters"><label>{copy("searchCards")}<input type="search" placeholder="{copy("searchCards")}" disabled></label><div class="filter-chips"><button type="button" class="rarity active" disabled>{copy("allRarities")}</button>{rarities}</div><div class="board-tabs">{arcana}</div></section>'
   '<div class="cardgrid card-atlas">'+''.join(items)+'</div>')

@app.api_route('/collection', methods=['GET', 'HEAD'], include_in_schema=False)
@app.api_route('/collection/', methods=['GET', 'HEAD'], include_in_schema=False)
async def collection_alias(request: Request):
 query = '?' + request.url.query if request.url.query else ''
 return RedirectResponse('/mine' + query, status_code=301)


@app.get("/cards",response_class=HTMLResponse)
async def seo_cards(request:Request,lang:str|None=None):
 lang=web_language(lang,request.headers.get("accept-language", ""),request.cookies.get("lang"));t=SEO_COPY[lang]
 description=f'{t["index"]}: {t["keywords"]}, {t["upright"]}, {t["reversed"]}, {t["reflection"]}.'
 head=_head(f'{t["index"]} | Arcana Daily',description,"/cards",lang)
 document=_page(head,_catalog_html(lang),lang,"/cards")
 return HTMLResponse(_stable_public_chrome(document,lang,request.url.path).replace('<main>', '<main class="page catalog" data-ssr-layout>',1),headers={"Vary":"Accept-Language"})

@app.get("/cards/{slug}",response_class=HTMLResponse)
async def seo(slug:str,request:Request,lang:str|None=None):
 c=BY_SLUG.get(slug)
 if not c:return not_found(request,lang)
 lang=web_language(lang,request.headers.get("accept-language", ""),request.cookies.get("lang"));t=SEO_COPY[lang];name=c.get(f"name_{lang}") or c["name_en"]
 keywords=c.get(f"keywords_{lang}") or c["keywords_en"];upright=c.get(f"upright_{lang}") or c["upright_en"];reversed=c.get(f"reversed_{lang}") or c["reversed_en"];reflection=c.get(f"reflection_{lang}") or c.get("reflection_en","")
 image=f"{SITE_URL}/assets/cards/{slug}.webp";canonical=f"{SITE_URL}/cards/{slug}?lang={lang}"
 description=card_description(c,lang)
 article=card_article(slug,lang)
 structured={"@context":"https://schema.org","@graph":[{"@type":"DefinedTerm","name":name,"description":description,"image":image,"inLanguage":lang,"url":canonical}]}
 head=_head(f'{name} — {t["meaning"]} | Arcana Daily',description,f"/cards/{slug}",lang,image,structured)
 if article and article['faq']:head+=jsonld(faq_schema(article['faq']))
 escaped_name = html.escape(name)
 meaning = html.escape(LABELS[lang][1])
 chips = ''.join(f'<span>{html.escape(k)}</span>' for k in keywords)
 image_box = resilient_image('/assets/cards/'+slug+'.webp', name, lang=lang)
 body = (f'<a href="/cards?lang={lang}">{meaning}</a><section class="detail-layout rarity-{c["rarity"]}">'
   f'<div class="detail-art"><div class="reveal-card">{image_box}</div></div><div><p class="eyebrow">{html.escape(_CATALOG_COPY["cardsEyebrow"][list(SUPPORTED_LANGS).index(lang)])}</p>'
   f'<h1>{escaped_name}</h1><span class="rarity {c["rarity"]}">{html.escape(_CATALOG_COPY["rarity_"+c["rarity"]][list(SUPPORTED_LANGS).index(lang)])}</span><div class="keyword-chips">{chips}</div>'
   f'<p id="ownership">{LABELS[lang][10]}</p><a class="button gold" href="/?lang={lang}#daily-entry">{LABELS[lang][9]}</a></div></section>'
   f'<section class="meaning-columns"><article class="surface"><h2>{t["upright"]}</h2><p>{html.escape(upright)}</p></article>'
   f'<article class="surface"><h2>{t["reversed"]}</h2><p>{html.escape(reversed)}</p></article></section>')
 if article:body += '<div class="public-article card-article">'+article['html']+'</div>'
 body += ownership_script(slug,lang)
 document=_page(head,body,lang,f"/cards/{slug}")
 return HTMLResponse(_stable_public_chrome(document,lang,request.url.path).replace('<main>', '<main class="page card-detail" data-ssr-layout>',1),headers={"Vary":"Accept-Language"})

def ownership_script(slug,lang):
 labels={"zh":["已拥有","未拥有"],"en":["Owned","Not owned"],"ja":["所持済み","未所持"],"ko":["보유 중","미보유"],"es":["En tu colección","Sin obtener"],"fr":["Possédée","Non possédée"],"de":["Im Besitz","Nicht im Besitz"]}[lang]
 errors={"zh":"暂时无法连接，请稍后重试。","en":"Unable to connect. Please try again.","ja":"接続できません。もう一度お試しください。","ko":"연결할 수 없습니다. 다시 시도해 주세요.","es":"No se pudo conectar. Inténtalo de nuevo.","fr":"Connexion impossible. Veuillez réessayer.","de":"Verbindung fehlgeschlagen. Bitte erneut versuchen."}
 retries={"zh":"重试","en":"Try again","ja":"再試行","ko":"다시 시도","es":"Reintentar","fr":"Réessayer","de":"Erneut versuchen"}
 copy=json.dumps({"slug":slug,"owned":labels[0],"missing":labels[1],"error":errors[lang],"retry":retries[lang]},ensure_ascii=False).replace('<','\\u003c')
 # Authentication remains in the browser; neither tokens nor account data enter cached HTML.
 return '<script>(()=>{const c='+copy+';let busy=false;async function load(){const node=document.getElementById("ownership"),token=localStorage.access_token;if(!node||!token||busy)return;busy=true;node.setAttribute("aria-busy","true");const old=node.querySelector("button");if(old)old.disabled=true;try{const r=await fetch("/api/me/collection/cards",{headers:{Authorization:"Bearer "+token}});if(!r.ok)throw Error("ownership unavailable");const data=await r.json();if(!Array.isArray(data.cards))throw Error("invalid ownership");const card=data.cards.find(v=>v.slug===c.slug);if(node.isConnected){node.textContent=card&&card.owned?c.owned:c.missing;node.removeAttribute("role")}}catch(e){if(node.isConnected){node.textContent=c.error+" ";node.setAttribute("role","alert");const button=document.createElement("button");button.type="button";button.textContent=c.retry;button.style.minWidth="44px";button.style.minHeight="44px";button.addEventListener("click",load);node.append(button)}}finally{busy=false;node.setAttribute("aria-busy","false")}}load()})()</script>'

@app.get("/refund",response_class=HTMLResponse)
@app.get("/privacy",response_class=HTMLResponse)
@app.get("/terms",response_class=HTMLResponse)
async def legal(request:Request,lang:str|None=None):
 lang=web_language(lang,request.headers.get("accept-language",""),request.cookies.get("lang"));path=request.url.path
 head='<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'+page_metadata(path,lang)+f'<style id="ssr-fallback-style">{SEO_STYLE}{CHROME_STYLE}</style>'
 body=legal_body(path.strip("/"),lang)
 document=_page(head,body,lang,path).replace('<main>', '<main class="page public-article" data-ssr-layout id="seo-content">',1)
 return HTMLResponse(_stable_public_chrome(document,lang,path),headers={"Vary":"Accept-Language"})

@app.get('/api/public-page')
async def public_page_api(request:Request,path:str='/',lang:str|None=None):
 language=web_language(lang,request.headers.get('accept-language',''),request.cookies.get('lang'))
 if path.startswith('/cards/') and path[7:] in BY_SLUG:
  article=card_article(path[7:],language)
  if not article:raise HTTPException(404,'article_not_available')
  return {**page_copy(path,language),**article}
 page=public_page(path,language,CARDS)
 if not page:raise HTTPException(404,'not_found')
 return page

@app.get('/tarot-meanings',response_class=HTMLResponse)
@app.get('/daily-tarot',response_class=HTMLResponse)
@app.get('/how-it-works',response_class=HTMLResponse)
@app.get('/about',response_class=HTMLResponse)
@app.get('/today',response_class=HTMLResponse)
@app.get('/today/archive',response_class=HTMLResponse)
@app.get('/today/{day}',response_class=HTMLResponse)
@app.get('/odds',response_class=HTMLResponse)
async def public_article(request:Request,lang:str|None=None,day:str|None=None):
 language=web_language(lang,request.headers.get('accept-language',''),request.cookies.get('lang'));path=request.url.path
 page=public_page(path,language,CARDS)
 if not page:return not_found(request,language)
 head=_head(page['title'],page['description'],path,language,structured=faq_schema(page['faq']) if page['faq'] else None)
 # Read the initial article before React replaces the root. Keep the article
 # in the same main slot for both server and client, rather than below the footer.
 document=_page(head,page['html'],language,path)
 document=document.replace('<main>', '<main class="page public-article" data-ssr-layout id="seo-content">',1)
 return HTMLResponse(_stable_public_chrome(document,language,path))

@app.get('/pricing', response_class=HTMLResponse)
@app.head('/pricing', include_in_schema=False)
async def pricing(request: Request, lang: str | None = None):
 language=web_language(lang,request.headers.get('accept-language',''),request.cookies.get('lang'))
 copy=page_copy('/pricing',language)
 document=_page(_head(copy['title'],copy['description'],'/pricing',language),pricing_body(language),language,'/pricing')
 document=document.replace('<main>', '<main class="page public-article" data-ssr-layout id="seo-content">',1)
 return HTMLResponse(_stable_public_chrome(document,language,'/pricing'))

@app.get('/llms.txt',response_class=PlainTextResponse)
@app.get('/llms-full.txt',response_class=PlainTextResponse)
async def llms(request:Request):
 return llms_text(CARDS,full=request.url.path=='/llms-full.txt')

@app.get("/sitemap.xml")
async def sitemap():
 paths=["/","/cards","/odds","/leaderboard","/connect","/privacy","/terms","/pricing",*PUBLIC_PATHS]+[f'/today/{d}' for d in archive_dates()]+[f'/cards/{c["slug"]}' for c in CARDS]
 # Omit dates when publication history cannot establish a real content update.
 dates={}
 urls=[]
 for path in paths:
  group=path
  if group not in dates:dates[group]=content_lastmod(ROOT,group)
  lastmod=f"<lastmod>{dates[group]}</lastmod>" if dates[group] else ""
  alternates="".join(f'<xhtml:link rel="alternate" hreflang="{lang}" href="{SITE_URL}{path}?lang={lang}"/>' for lang in SUPPORTED_LANGS)
  alternates+=f'<xhtml:link rel="alternate" hreflang="x-default" href="{SITE_URL}{path}?lang=en"/>'
  for lang in SUPPORTED_LANGS:urls.append(f"<url><loc>{SITE_URL}{path}?lang={lang}</loc>{lastmod}{alternates}</url>")
 xml='<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">'+''.join(urls)+'</urlset>'
 return Response(xml,media_type="application/xml")

@app.get("/robots.txt",response_class=PlainTextResponse)
async def robots():return robots_body()

_NOT_FOUND_COPY = {
 'notFound': ('这张星图尚未绘制', 'This constellation is uncharted', 'まだ描かれていない星座', '아직 그려지지 않은 별자리', 'Esta constelación no está trazada', 'Cette constellation reste à découvrir', 'Dieses Sternbild ist noch unentdeckt'),
 'notFoundBody': ('页面不存在，回到今日重新开始。', 'This page does not exist. Return to today’s ritual.', 'ページが見つかりません。今日の儀式へ戻りましょう。', '페이지가 없습니다. 오늘의 의식으로 돌아가세요.', 'Esta página no existe. Vuelve al ritual de hoy.', 'Cette page n’existe pas. Revenez au rituel du jour.', 'Diese Seite existiert nicht. Zurück zum heutigen Ritual.'),
 'backHome': ('返回首页', 'Back home', 'ホームへ戻る', '홈으로', 'Volver al inicio', 'Retour à l’accueil', 'Zur Startseite'),
}

def not_found(request, lang=None):
 language=web_language(lang,request.headers.get("accept-language",""),request.cookies.get("lang"))
 copy=page_copy('/404',language)
 i=SUPPORTED_LANGS.index(language)
 title,description,back=(html.escape(_NOT_FOUND_COPY[key][i]) for key in ('notFound','notFoundBody','backHome'))
 art=resilient_image('/assets/cards/card-back.webp', lang=language, width=80, height=120)
 body=(f'<p class="eyebrow">404</p><h1>{title}</h1><p>{description}</p>'
       f'<section class="empty-state">{art}<h2>{title}</h2><a class="button" href="/?lang={language}">{back}</a></section>')
 head=_head(copy['title'],copy['description'],request.url.path,language)+'<meta name="robots" content="noindex, nofollow">'
 document=_page(head,body,language,request.url.path).replace('<main>', '<main class="page not-found" data-ssr-layout>',1)
 return HTMLResponse(_stable_public_chrome(document,language,request.url.path),status_code=404)

@app.get("/api/site-metadata")
async def site_metadata(request:Request,path:str="/",lang:str|None=None):
 language=web_language(lang,request.headers.get("accept-language",""),request.cookies.get("lang"))
 copy=page_copy(path,language)
 if path=="/cards":
  t=SEO_COPY[language]
  copy={"title":f'{t["index"]} | Arcana Daily',"description":f'{t["index"]}: {t["keywords"]}, {t["upright"]}, {t["reversed"]}, {t["reflection"]}.'}
 elif path.startswith("/cards/") and path[7:] in BY_SLUG:
  c=BY_SLUG[path[7:]];t=SEO_COPY[language];name=c.get(f"name_{language}") or c['name_en'];keywords=c.get(f"keywords_{language}") or c['keywords_en']
  copy={"title":f'{name} — {t["meaning"]} | Arcana Daily',"description":card_description(c,language)}
 return {**copy,"lang":language,"html_lang":HTML_LANGS[language]}

@app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
async def spa(path:str,request:Request,lang:str|None=None):
 key=os.environ.get("INDEXNOW_KEY", "")
 if key and re.fullmatch(r"[A-Za-z0-9-]{8,128}",key) and path == key+".txt":
  return PlainTextResponse(key)
 p=(DIST/path).resolve()
 if p.is_relative_to(DIST.resolve()) and p.is_file() and p.suffix != ".html":return FileResponse(p)
 if path.partition("/")[0] in {"api","assets","downloads","skill"}:raise HTTPException(404,"not_found")
 known={"","odds","leaderboard","connect","mine","profile","login","billing/return","admin","admin/login","auth/github/callback","auth/google/callback","spread","day","day-card"}
 normalized=path.rstrip("/")
 if normalized not in known and not re.fullmatch(r"verify/[^/]+",normalized):return not_found(request,lang)
 if normalized != path:
  query = "?" + request.url.query if request.url.query else ""
  return RedirectResponse("/"+normalized+query, status_code=308)
 index=DIST/"index.html"
 if index.exists():
  language=web_language(lang,request.headers.get("accept-language",""),request.cookies.get("lang"))
  document=index.read_text()
  document=re.sub(r'<html[^>]*>',f'<html lang="{HTML_LANGS[language]}">',document,count=1,flags=re.I)
  document=re.sub(r'<title>.*?</title>|<meta\b(?=[^>]*(?:name=["\'](?:description|twitter:[^"\']+)["\']|property=["\']og:[^"\']+["\']))[^>]*>|<link\b(?=[^>]*rel=["\'](?:canonical|alternate)["\'])[^>]*>', '',document,flags=re.I|re.S)
  public_path='/'+path
  extra=page_metadata(public_path,language)
  if public_path not in ["/","/odds","/leaderboard","/connect"]:extra+='<meta name="robots" content="noindex, nofollow">'
  document=document.replace('</head>',extra+'</head>')
  if public_path == '/':
   shell = _stable_public_chrome(chrome(home_body(language), public_path, language), language, public_path)
   shell = shell.replace('<main>', '<main class="home ritual-page ritual-daily">', 1)
   document = document.replace('<div id="root"></div>', '<div id="root">'+shell+'</div>', 1)
  return HTMLResponse(document,headers={"Vary":"Accept-Language"})
 return html_failure(request)
