# Arcana Daily

AI tarot web app for entertainment and self-reflection: deterministic daily card, three-card spreads, SSE-streamed readings, generated day-card artwork, 78 card meanings with SEO pages, email + GitHub/Google login, Stripe subscription billing (hosted Checkout), and a remote MCP server.

Live demo: https://tarot.maxime-she.site

[中文说明](README.zh-CN.md)

No real payments are accepted in the demo deployment. Readings are not predictions or professional advice. 18+.

## Tech stack

- Frontend: React (Vite SPA)
- Backend: FastAPI + PostgreSQL + Redis
- Billing: Stripe hosted Checkout + webhooks
- Deployment: Docker Compose, Traefik reverse proxy

## Run with Docker Compose

```bash
cp .env.example .env   # fill in your own secrets
docker compose up -d --build
```

Persistent data lives in relative bind mounts under `./volumes/` (created automatically, git-ignored):

| Host path | Container path | Service |
| --- | --- | --- |
| `./volumes/postgres` | `/var/lib/postgresql/data` | postgres |
| `./volumes/redis` | `/data` | redis |
| `./volumes/app` | `/data` | tarot |

Notes for your own deployment:

- The compose file ships with Traefik labels for the demo domain and expects an external `traefik-net` network. If you do not run Traefik, remove the `labels:` blocks and the `traefik-net` network, and publish the app port (8011) directly instead.
- All secrets come from `.env` (see `.env.example`); never commit a real `.env`.
- To keep data on a different disk, replace `./volumes` with a symlink to your target directory — the relative paths in the compose file stay unchanged.

## License

GPL-3.0. See [LICENSE](LICENSE).
