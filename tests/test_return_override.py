import pytest
from fastapi import HTTPException
from app.routers import billing

@pytest.mark.parametrize('mode,url,ok', [
    ('test_mode', '', True),
    ('live_mode', '', True),
    ('test_mode', 'https://stage.example.invalid/billing/return', True),
    ('live_mode', 'https://stage.example.invalid/billing/return', False),
    ('test_mode', 'http://stage.example.invalid/billing/return', False),
    ('test_mode', billing.RETURN_URL, False),
    ('test_mode', 'https://x@y.example.invalid/billing/return', False),
    ('test_mode', 'https://stage.example.invalid/elsewhere', False),
])
def test_isolated_return(monkeypatch, mode, url, ok):
    monkeypatch.setattr(billing.settings, 'DODO_ENVIRONMENT', mode)
    monkeypatch.setattr(billing.settings, 'DODO_TEST_RETURN_URL', url)
    if ok:
        assert billing._checkout_return_url() == (url or billing.RETURN_URL)
    else:
        with pytest.raises(HTTPException) as err:
            billing._checkout_return_url()
        assert err.value.status_code == 503

@pytest.mark.asyncio
@pytest.mark.parametrize('mode,accepted', [('test_mode', True), ('live_mode', False)])
async def test_checkout_passes_override_only_in_sandbox(monkeypatch, mode, accepted):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    import uuid

    url = 'https://stage.example.invalid/billing/return'
    for key, value in {'DODO_ENVIRONMENT': mode, 'DODO_TEST_RETURN_URL': url,
                       'DODO_API_KEY': 'fixture-only', 'DODO_PRODUCT_ID': 'fixture-only',
                       'BILLING_ENABLED': True}.items():
        monkeypatch.setattr(billing.settings, key, value)
    monkeypatch.setattr(billing, 'user_is_pro', AsyncMock(return_value=False))
    create = AsyncMock(return_value=SimpleNamespace(checkout_url='https://checkout.example.invalid'))
    client = AsyncMock()
    monkeypatch.setattr(billing, '_client', lambda: SimpleNamespace(checkout_sessions=SimpleNamespace(create=create)))
    user = SimpleNamespace(id=uuid.uuid4(), email='fixture@example.invalid', name='Fixture')
    if accepted:
        assert await billing.checkout(user, client) == {'checkout_url': 'https://checkout.example.invalid'}
        assert create.await_args.kwargs['return_url'] == url
    else:
        with pytest.raises(HTTPException) as err:
            await billing.checkout(user, client)
        assert err.value.status_code == 503
        create.assert_not_awaited()
