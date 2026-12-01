from __future__ import annotations
import html, json, os
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from app.config import settings
from app.database import Base, async_session_factory, engine
from app.models import Card
from app.routers import admin, analytics, auth, credits, oauth, redeem
from app.services.auth_service import backfill_signup_credits, seed_admin
from app.tarot_api import CARDS, BY_SLUG, DATA, router as tarot_router

ROOT=Path(__file__).parents[1]; DIST=ROOT/"frontend/dist"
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
@app.get("/cards/{slug}",response_class=HTMLResponse)
async def seo(slug:str,lang:str="en"):
 c=BY_SLUG.get(slug)
 if not c:raise HTTPException(404,"card not found")
 zh=lang.startswith("zh");name=html.escape(c["name_zh" if zh else "name_en"]);up=html.escape(c["upright_zh" if zh else "upright_en"]);rev=html.escape(c["reversed_zh" if zh else "reversed_en"])
 return f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><link rel="stylesheet" href="/assets/index.css"><title>{name} — Arcana Daily</title><body style="background:#050817;color:#eee;font-family:system-ui"><main style="max-width:700px;margin:60px auto;padding:20px"><a href="/cards">← Arcana Daily</a><h1>{name}</h1><img style="width:280px" src="/assets/cards/{slug}.webp"><h2>Upright / 正位</h2><p>{up}</p><h2>Reversed / 逆位</h2><p>{rev}</p></main>'
@app.get("/{path:path}")
async def spa(path:str):
 p=DIST/path
 if p.is_file():return FileResponse(p)
 index=DIST/"index.html"
 if index.exists():return FileResponse(index)
 raise HTTPException(404,"frontend not built")
