# Billing providers: Dodo (default) / Stripe

Tarot Pro ($9.99/month) billing supports two payment providers behind one
entitlement model (`subscriptions` table + daily-limit enforcement). The
active provider is chosen by environment variable; production currently runs
Dodo in test mode. Switching providers does not change prices, limits, or
the frontend flow (checkout redirect → `/billing/return` polling → in-site
cancel confirmation).

## Environment variables

| Variable | Meaning |
|---|---|
| `BILLING_ENABLED` | Master switch for checkout/cancel |
| `BILLING_PROVIDER` | `dodo` (default) or `stripe` |
| `DODO_API_KEY` / `DODO_PRODUCT_ID` / `DODO_ENVIRONMENT` | Dodo credentials, product, `test_mode`/`live_mode` |
| `DODO_WEBHOOK_SECRET` / `DODO_LIVE_WEBHOOK_SECRET` | Dodo webhook signing secrets |
| `STRIPE_SECRET_KEY` | Stripe secret key; `sk_test_…` = test mode, `sk_live_…` = live mode |
| `STRIPE_WEBHOOK_SECRET` | Stripe webhook endpoint signing secret (`whsec_…`) |
| `STRIPE_PRICE_ID` | Recurring Price id for Pro ($9.99/month) |
| `STRIPE_PUBLISHABLE_KEY` | Publishable key (not required by the current redirect flow) |

Secrets live only in the server `.env`; never commit real values.

`GET /api/v1/billing/public-config` returns `provider` and `environment`
(for Stripe, derived from the secret-key prefix).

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
- Webhooks are routed by signature header (`stripe-signature` vs Dodo's
  `webhook-signature`), so events from either provider are accepted
  regardless of the current `BILLING_PROVIDER` value. Receipts are deduped
  in `webhook_events` (Stripe ids namespaced as `stripe:<event_id>`).
- Cancel uses `subscriptions.modify(cancel_at_period_end=true)` to keep the
  existing in-site confirmation UX; Pro remains active until period end.

## Switching to Stripe test mode

1. Set `STRIPE_SECRET_KEY` (`sk_test_…`), `STRIPE_PRICE_ID`,
   `STRIPE_WEBHOOK_SECRET` in the server `.env`.
2. Set `BILLING_PROVIDER=stripe`, keep `BILLING_ENABLED=true`.
3. Restart the backend, verify `public-config` shows
   `provider=stripe, environment=test_mode`, then run a test-card checkout
   (4242…) end to end: checkout → webhook → Pro active → cancel.

## Going live with Stripe

1. Complete Stripe account activation (legal entity + bank account for the
   account country) and product review if prompted.
2. Recreate the Product/Price and webhook endpoint in live mode.
3. Replace the three `STRIPE_*` values with live ones (`sk_live_…`),
   restart, verify `environment=live_mode`, and smoke-test with a real card
   (checkout → webhook → Pro → cancel → refund the test charge).
4. Rotate any key that ever passed through chat or logs before live use.
