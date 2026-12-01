from __future__ import annotations
import html, json, os
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from app.config import settings
from app.database import Base, async_session_factory, engine
from app.models import Card
from app.routers import admin, analytics, auth, credits, oauth, redeem
from app.services.auth_service import backfill_signup_credits, seed_admin
from app.tarot_api import CARDS, BY_SLUG, DATA, router as tarot_router

ROOT=Path(__file__).parents[1]; DIST=ROOT/"frontend/dist"
SITE_URL="https://tarot.maxime-she.site"
SEO_STYLE="""*{box-sizing:border-box}html{scroll-padding-top:80px}body{margin:0;background:#050817;color:#eee;font-family:system-ui,-apple-system,sans-serif;line-height:1.7;overflow-x:hidden}main{max-width:1000px;margin:48px auto;padding:24px}a{color:#e6c36a;min-height:40px}h1,h2{font-family:Georgia,serif;color:#f7e7b1;scroll-margin-top:80px}.card-detail{display:grid;grid-template-columns:minmax(220px,300px) minmax(0,1fr);gap:36px;align-items:start}.card-detail img{width:100%;border:1px solid #9f7b35;border-radius:12px}.keywords{color:#e6c36a;overflow-wrap:anywhere}.card-list{display:grid;grid-template-columns:repeat(auto-fill,minmax(130px,1fr));gap:18px;padding:0;list-style:none}.card-list a{display:block;border:1px solid #3b3158;border-radius:8px;text-decoration:none;background:#0b1027;overflow:hidden}.card-list img{display:block;width:100%;aspect-ratio:2/3;object-fit:cover;background:#151e42}.card-list span{display:grid;place-items:center;min-height:48px;padding:6px;text-align:center}@media(max-width:650px){main{width:100%;margin:20px auto;padding:16px}h1{font-size:34px;line-height:1.15}.card-detail{grid-template-columns:1fr}.card-detail img{max-width:280px;margin:auto}.card-list{grid-template-columns:repeat(3,minmax(0,1fr));gap:9px}.card-list span{font-size:13px}.keywords{white-space:normal}}"""

def _head(title:str,description:str,canonical:str,image:str|None=None)->str:
 title=html.escape(title);description=html.escape(description,quote=True);canonical=html.escape(canonical,quote=True)
 og_image=f'<meta property="og:image" content="{html.escape(image,quote=True)}">' if image else ""
 return f'''<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><meta name="description" content="{description}"><meta property="og:title" content="{title}"><meta property="og:description" content="{description}">{og_image}<link rel="canonical" href="{canonical}"><style>{SEO_STYLE}</style>'''

def _page(head:str,body:str)->str:
 return f'<!doctype html><html lang="zh-CN"><head>{head}</head><body><main>{body}</main></body></html>'
@asynccontextmanager
async def lifespan(app):
 async with engine.begin() as conn:await conn.run_sync(Base.metadata.create_all)
 async with async_session_factory() as db:
  async with db.begin():
   await seed_admin(db)
   await backfill_signup_credits(db)
   if not (await db.execute(select(Card.slug).limit(1))).scalar_one_or_none():db.add_all([Card(slug=c["slug"],data=c) for c in CARDS])
 yield
app=FastAPI(title=settings.APP_NAME,version="2.0.0",lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=settings.CORS_ORIGINS,allow_credentials=True,allow_methods=["*"],allow_headers=["*"])
app.include_router(auth.router,prefix="/api/v1");app.include_router(oauth.router,prefix="/api/v1");app.include_router(admin.router,prefix="/api/v1");app.include_router(analytics.router,prefix="/api/v1");app.include_router(redeem.router,prefix="/api/v1");app.include_router(credits.router);app.include_router(tarot_router)
@app.exception_handler(HTTPException)
async def http_error(req:Request,exc:HTTPException):return JSONResponse({"error":exc.detail},status_code=exc.status_code)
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
@app.get("/skill/tarot-day-card.md")
async def old_skill():return FileResponse(ROOT/"skill/tarot-day-card.md",filename="tarot-day-card.md")
@app.get("/downloads/tarot-mcp-skill.tar.gz")
async def skill_bundle():return FileResponse(ROOT/"static/tarot-mcp-skill.tar.gz",media_type="application/gzip",filename="tarot-mcp-skill.tar.gz")
@app.get("/cards",response_class=HTMLResponse)
async def seo_cards():
 items="".join(f'<li><a href="/cards/{html.escape(c["slug"])}"><img loading="lazy" src="/assets/cards/{html.escape(c["slug"])}.webp" alt="{html.escape(c["name_zh"])} {html.escape(c["name_en"])}"><span>{html.escape(c["name_zh"])}<br>{html.escape(c["name_en"])}</span></a></li>' for c in CARDS)
 description="探索完整的 78 张塔罗牌牌义，包含中英文牌名、关键词、正位与逆位解读及反思问题。"
 return _page(_head("78 张塔罗牌牌义 | Arcana Daily",description,f"{SITE_URL}/cards"),f'<nav><a href="/">← 返回首页</a></nav><h1>78 张塔罗牌牌义</h1><p>{description}</p><ul class="card-list">{items}</ul>')

@app.get("/cards/{slug}",response_class=HTMLResponse)
async def seo(slug:str):
 c=BY_SLUG.get(slug)
 if not c:raise HTTPException(404,"card not found")
 name_zh=html.escape(c["name_zh"]);name_en=html.escape(c["name_en"])
 kw_zh="、".join(html.escape(x) for x in c["keywords_zh"]);kw_en=", ".join(html.escape(x) for x in c["keywords_en"])
 image=f"{SITE_URL}/assets/cards/{slug}.webp";canonical=f"{SITE_URL}/cards/{slug}"
 description=f'{c["name_zh"]}（{c["name_en"]}）塔罗牌义：关键词{c["keywords_zh"][0]}、{c["keywords_zh"][1]}，了解正位、逆位含义与反思问题。'
 body=f'''<nav><a href="/cards">← 全部 78 张牌</a> · <a href="/">首页</a></nav><h1>{name_zh} {name_en}</h1><div class="card-detail"><img src="/assets/cards/{slug}.webp" alt="{name_zh} {name_en} 塔罗牌牌面"><article><h2>关键词 / Keywords</h2><p class="keywords">{kw_zh}<br>{kw_en}</p><h2>正位牌义 / Upright Meaning</h2><p lang="zh-CN">{html.escape(c["upright_zh"])}</p><p lang="en">{html.escape(c["upright_en"])}</p><h2>逆位牌义 / Reversed Meaning</h2><p lang="zh-CN">{html.escape(c["reversed_zh"])}</p><p lang="en">{html.escape(c["reversed_en"])}</p><h2>反思问题 / Reflection Question</h2><p lang="zh-CN">{html.escape(c["reflection_zh"])}</p><p lang="en">{html.escape(c["reflection_en"])}</p></article></div><p><a href="/cards">浏览全部牌义</a> · <a href="/">返回 Arcana Daily 首页</a></p>'''
 return _page(_head(f"{c['name_zh']} {c['name_en']} 塔罗牌义 | Arcana Daily",description,canonical,image),body)

@app.get("/sitemap.xml")
async def sitemap():
 paths=["/","/cards"]+[f'/cards/{c["slug"]}' for c in CARDS]+["/connect","/privacy","/terms"]
 urls="".join(f"<url><loc>{SITE_URL}{path}</loc><lastmod>2026-12-01</lastmod></url>" for path in paths)
 xml=f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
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
