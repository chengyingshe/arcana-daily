"""Static text assets compress; API, SSE and document contracts stay untouched."""
import asyncio
import httpx
from starlette.responses import Response
from app.web_compression import PublicAssetCompression


def request(path, encoding='gzip'):
    async def endpoint(scope, receive, send):
        kind='text/event-stream' if path.startswith('/api/') else 'text/css'
        await Response('x'*5000, media_type=kind,
                       headers={'Cache-Control':'private, no-cache'})(scope,receive,send)
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=PublicAssetCompression(endpoint)),base_url='http://isolated') as client:
            return await client.get(path,headers={'Accept-Encoding':encoding})
    return asyncio.run(run())


def test_only_compiled_text_assets_are_compressed():
    for path in ['/assets/index-test.js','/assets/index-test.css']:
        response=request(path)
        assert response.headers['content-encoding']=='gzip'
        assert response.text=='x'*5000
        assert 'Accept-Encoding' in response.headers['vary']
        assert response.headers['cache-control']=='private, no-cache'


def test_api_streams_html_and_images_are_unchanged():
    for path in ['/api/reading/stream','/api/v1/auth/me','/privacy','/assets/cards/the-star.webp']:
        response=request(path)
        assert 'content-encoding' not in response.headers
        assert response.text=='x'*5000


def test_identity_client_gets_uncompressed_asset():
    assert 'content-encoding' not in request('/assets/main.js','identity').headers
