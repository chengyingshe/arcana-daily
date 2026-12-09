"""Manual browser fixture ONLY; run on loopback with lifespan disabled.

Fault injection affects this dedicated process, never the normal service.
All document rendering fails; API routes are deliberately not mounted.
"""
from unittest.mock import Mock
from fastapi import FastAPI
from app import main

main._page = Mock(side_effect=RuntimeError("isolated SSR render fault"))
app = FastAPI()
app.middleware("http")(main.response_cache_policy)
app.add_exception_handler(main.HTTPException, main.http_error)
for route in main.app.routes:
    if getattr(route, "endpoint", None) in (main.legal, main.public_article, main.seo_cards, main.seo, main.card_image):
        app.router.routes.append(route)
