# Arcana Daily

AI 塔罗 Web 应用，定位娱乐与自我反思：确定性每日一牌、三牌牌阵、SSE 流式解读、AI 生成今日牌面、78 张牌义与 SEO 页面、邮箱 + GitHub/Google 登录、Stripe 订阅付费（托管 Checkout）、远程 MCP 服务。

在线体验：https://tarot.maxime-she.site

演示部署不接受真实付款。解读不是预测，也不是专业建议。18+。

[English](README.md)

## 技术栈

- 前端：React（Vite SPA）
- 后端：FastAPI + PostgreSQL + Redis
- 付费：Stripe 托管 Checkout + webhook
- 部署：Docker Compose、Traefik 反向代理

## 用 Docker Compose 运行

```bash
cp .env.example .env   # 填入你自己的密钥
docker compose up -d --build
```

持久化数据使用相对路径 bind mount，位于 `./volumes/` 下（自动创建，已加入 .gitignore）：

| 宿主机路径 | 容器路径 | 服务 |
| --- | --- | --- |
| `./volumes/postgres` | `/var/lib/postgresql/data` | postgres |
| `./volumes/redis` | `/data` | redis |
| `./volumes/app` | `/data` | tarot |

自行部署注意事项：

- compose 文件自带演示域名的 Traefik labels，并依赖外部 `traefik-net` 网络。如果你不用 Traefik，请删掉 `labels:` 段和 `traefik-net` 网络，改为直接发布应用端口（8011）。
- 所有密钥都来自 `.env`（见 `.env.example`）；不要把真实 `.env` 提交进仓库。
- 想把数据放到别的磁盘时，把 `./volumes` 换成指向目标目录的软链即可，compose 文件里的相对路径不用改。

## 许可证

GPL-3.0，见 [LICENSE](LICENSE)。
