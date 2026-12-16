# Billing: Stripe

Tarot Pro ($9.99/month) billing runs on Stripe only: hosted Checkout
(subscription mode, card only) → webhook-driven entitlements
(`subscriptions` table + daily-limit enforcement) → in-site cancel
confirmation. There is no provider switch.

> **Deploy warning:** fill `STRIPE_SECRET_KEY`, `STRIPE_PRICE_ID` and
> `STRIPE_WEBHOOK_SECRET` in the server `.env` **before** deploying or
> enabling billing. If the secret key or Price id is missing,
> `billing_enabled` stays `false` even with `BILLING_ENABLED=true`, the
> purchase entry degrades to the intent/"coming soon" flow, and
> checkout/cancel return `503 billing_unavailable` instead of failing.

## Environment variables

| Variable | Meaning |
|---|---|
| `BILLING_ENABLED` | Master switch for checkout/cancel (still requires the Stripe key + Price below) |
| `STRIPE_SECRET_KEY` | Stripe secret key; `sk_test_…` = test mode, `sk_live_…` = live mode |
| `STRIPE_WEBHOOK_SECRET` | Stripe webhook endpoint signing secret (`whsec_…`) |
| `STRIPE_PRICE_ID` | Recurring Price id for Pro ($9.99/month) |
| `STRIPE_PUBLISHABLE_KEY` | Publishable key (not required by the current redirect flow) |

Secrets live only in the server `.env`; never commit real values.

`GET /api/v1/billing/public-config` returns `provider: "stripe"`,
`environment` (derived from the secret-key prefix) and the effective
`billing_enabled` (master switch **and** key/Price configured). The
`billing_enabled` in `GET /api/v1/billing/status` uses the same rule.

## Stripe dashboard setup

1. Create Product **Arcana Daily Pro** with a recurring Price of
   **US$9.99 / month**; put the Price id in `STRIPE_PRICE_ID`.
2. Add a webhook endpoint pointing to
   `https://tarot.maxime-she.site/api/v1/billing/webhook` with events:
   - `checkout.session.completed`
   - `customer.subscription.updated`
   - `customer.subscription.deleted`
   - `invoice.paid`
   - `invoice.payment_failed`
3. Put the endpoint signing secret in `STRIPE_WEBHOOK_SECRET`.

Notes:

- Checkout enables **card payments only**. Alipay/WeChat Pay terms prohibit
  tarot/fortune-telling services, so those methods must stay disabled.
- The webhook accepts only Stripe-signed deliveries (`stripe-signature`
  header, verified against `STRIPE_WEBHOOK_SECRET`). Receipts are deduped
  in `webhook_events` with ids namespaced as `stripe:<event_id>`, so
  duplicate deliveries are idempotent.
- Cancel uses `subscriptions.modify(cancel_at_period_end=true)` to keep the
  in-site confirmation UX; Pro remains active until period end.
- Legacy subscription columns from the previous provider remain in the
  database to avoid a destructive migration; no code reads or writes them.

## Test mode first

1. In the Stripe dashboard test mode, create the Product/Price and webhook
   endpoint above.
2. Set `STRIPE_SECRET_KEY` (`sk_test_…`), `STRIPE_PRICE_ID`,
   `STRIPE_WEBHOOK_SECRET` in the server `.env`, keep
   `BILLING_ENABLED=true`.
3. Restart the backend, verify `public-config` shows
   `provider=stripe, environment=test_mode, billing_enabled=true`, then run
   a test-card checkout (4242…) end to end: checkout → webhook → Pro
   active → cancel.

## Going live

1. Complete Stripe account activation (legal entity + bank account for the
   account country) and product review if prompted.
2. Recreate the Product/Price and webhook endpoint in live mode.
3. Replace the three `STRIPE_*` values with live ones (`sk_live_…`),
   restart, verify `environment=live_mode`, and smoke-test with a real card
   (checkout → webhook → Pro → cancel → refund the test charge).
4. Rotate any key that ever passed through chat or logs before live use.
