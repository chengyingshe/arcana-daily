---
name: tarot-day-card
description: Turn today's connected context into a privacy-filtered reflective tarot journal card.
---

# Tarot Day Card

1. Collect only today's information from tools the user already connected: calendar events, notes created or edited today, completed tasks, and today's repository commit summaries. Skip unavailable sources and never invent entries.
2. Summarize 3–6 themes: what happened, relevant collaboration, mood, and turning points. Remove exact money amounts, secrets, credentials, other people's private details, and unreleased project details; retain only broad themes.
3. If any clearly sensitive detail remains, show the summary and ask before sending it. Otherwise call directly and include the sent summary with the result for verification.
4. Call `tarot_day_card(day_summary, local_date, lang)` via the Arcana Daily MCP server. Free registered users have 1 day card and 3 three-card spreads per day (Asia/Shanghai), with unlimited daily cards; Pro has unlimited day cards and spreads. Guests have 3 combined generations. Never bypass limits.
   If the user expresses self-harm or severe distress, stop the tarot flow and provide supportive resources only (China: 12356; international: findahelpline.org). Do not draw cards, attach images, or rephrase to bypass crisis protection.
5. Present the image, card name, reading, and reflection question. Explain that this is entertainment and reflection, not prediction.
6. Only with user approval, save `tarot-journal/YYYY-MM-DD.md` containing the summary, card name, image URL, reading, and reflection question.
