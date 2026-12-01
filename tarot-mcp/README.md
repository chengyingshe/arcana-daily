# Arcana Daily — Tarot MCP

把你的 coding agent 接上塔罗：agent 读取你今天的日历、备忘录、任务和提交，总结这一天，再调用 MCP 生成一张独一无二的「今日之牌」（AI 生成牌面 + 反思解读）。

## 接入（远程，推荐）

先在网站注册账号，到「个人页 → MCP 接入」创建 API key。生成结果会按账号保存，在网站「我的塔罗」里能看到全部牌面与解读。

**Claude Code：**

```bash
claude mcp add --transport http arcana-tarot https://tarot.maxime-she.site/mcp --header "Authorization: Bearer <你的API key>"
```

**Cursor / 其他支持远程 MCP 的客户端**（mcp.json）：

```json
{
  "mcpServers": {
    "arcana-tarot": {
      "url": "https://tarot.maxime-she.site/mcp",
      "headers": { "Authorization": "Bearer <你的API key>" }
    }
  }
}
```

**本地 stdio 版**（不支持远程 MCP 的客户端）：

```bash
pip install "mcp<2" httpx pillow
python server.py --stdio
```

可选环境变量：`TAROT_DEVICE_ID`（给自己定一个固定 id，今日牌与额度按它计算）、`TAROT_API_BASE`（默认 https://tarot.maxime-she.site）。

## 工具

- `tarot_day_card(day_summary, local_date?, lang?)` — 把一天的总结变成专属塔罗牌（图 + 解读 + 反思问题），约 30–60 秒；登录用户免费，每人每天最多 5 次。
- `tarot_daily_card(question?, lang?)` — 经典每日一牌（同一天同一张）。
- `tarot_draw_spread(question, lang?)` — 三牌深度解读（过去 / 现在 / 下一步）。
- `tarot_card_meaning(card, lang?)` — 查任意牌的正逆位牌义。

## 隐私

MCP 只接收 agent 传来的总结文本，不直接访问你的日历或备忘录；后端不保存总结原文，只保存哈希与生成结果。总结里请不要放密钥、金额或他人隐私——配套 Skill 会指示 agent 只传主题。

## 配套 Skill

`skill/tarot-day-card/SKILL.md` 告诉 agent 如何自动收集今日上下文（日历、备忘录、任务、git 提交）、脱敏总结、调用 MCP 并把今日之牌存进塔罗日记。把该目录放进你的 agent 的 skills 目录即可。

娱乐与自我反思用途，非预测。18+。
