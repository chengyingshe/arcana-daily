"""Release limits must not be presented as legacy credits or 5/day."""
import importlib.util
from pathlib import Path
import httpx
import pytest

spec = importlib.util.spec_from_file_location('mcp_limits', Path(__file__).resolve().parents[1]/'tarot-mcp/server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)

@pytest.mark.asyncio
@pytest.mark.parametrize('lang', server.SUPPORTED_LANGS)
@pytest.mark.parametrize('tool', ['tarot_day_card', 'tarot_draw_spread'])
@pytest.mark.parametrize('status', [402, 429])
async def test_limit_message(monkeypatch, lang, tool, status):
    client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda request: httpx.Response(status, json={'code':'free_limit_reached'}))
    monkeypatch.setattr(server.httpx, 'AsyncClient', lambda: client(transport=transport))
    monkeypatch.setattr(server, '_api_key', lambda ctx: 'test-only-key')
    args = {'ctx':None, 'lang':lang}
    args['day_summary' if tool == 'tarot_day_card' else 'question'] = 'Ordinary reflection'
    result = await getattr(server, tool)(**args)
    assert result == [server.LIMIT_MESSAGES[lang]]
    assert '5/day' not in result[0]
