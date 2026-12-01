---
name: tarot-day-card
description: Turn today's connected context into a privacy-filtered reflective tarot journal card.
---

# Tarot Day Card

1. Collect only today's information from tools the user already connected: calendar events, notes created or edited today, completed tasks, and today's repository commit summaries. Skip unavailable sources and never invent entries.
2. Summarize 3–6 themes: what happened, relevant collaboration, mood, and turning points. Remove exact money amounts, secrets, credentials, other people's private details, and unreleased project details; retain only broad themes.
3. If any clearly sensitive detail remains, show the summary and ask before sending it. Otherwise call directly and include the sent summary with the result for verification.
4. Call `tarot_day_card(day_summary, date, lang)` via the Arcana Daily MCP server. Registered users currently generate for free; if the credits system is re-enabled, a day card costs 2 credits and a three-card spread costs 1 credit.
5. Present the image, card name, reading, and reflection question. Explain that this is entertainment and reflection, not prediction.
6. Only with user approval, save `tarot-journal/YYYY-MM-DD.md` containing the summary, card name, image URL, reading, and reflection question.
