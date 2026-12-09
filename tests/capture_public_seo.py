"""Record real in-process HTTP SEO evidence; no network or production services."""
import asyncio
import html
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import httpx
from app.main import app, CARDS
from app.i18n import SUPPORTED_LANGS
from app.web_public import PUBLIC_PATHS, archive_dates

async def capture():
    evidence=Path('/home/ubuntu/tarot-v211-evidence/round3/seo')
    evidence.mkdir(parents=True,exist_ok=True)
    routes=['/','/cards','/odds','/leaderboard','/connect','/privacy','/terms',*PUBLIC_PATHS]+['/today/'+str(d) for d in archive_dates()]+['/cards/'+c['slug'] for c in CARDS]
    rows=[]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
        for path in routes:
            for lang in SUPPORTED_LANGS:
                r=await client.get(path,params={'lang':lang})
                assert r.status_code==200,(path,lang,r.status_code)
                schemas=[json.loads(s) for s in re.findall(r'application/ld\+json">(.*?)</script>',r.text)]
                for schema in schemas:
                    assert schema['@context']=='https://schema.org'
                    if schema.get('@type')=='BreadcrumbList':
                        assert [i['position'] for i in schema['itemListElement']]==list(range(1,len(schema['itemListElement'])+1))
                rows.append({'path':path,'lang':lang,'status':r.status_code,'title':html.unescape(re.search('<title>(.*?)</title>',r.text).group(1)),'jsonld':schemas,'cache_control':r.headers.get('cache-control'),'vary':r.headers.get('vary')})
        for path in ['/sitemap.xml','/llms.txt','/llms-full.txt']:
            r=await client.get(path)
            assert r.status_code==200
            (evidence/path.strip('/')).write_text(r.text)
        root=ET.fromstring((evidence/'sitemap.xml').read_text())
        assert len(root)==len(routes)*len(SUPPORTED_LANGS)
    (evidence/'route-language-schema-matrix.json').write_text(json.dumps({'boundary':'In-process ASGI HTTP, no lifespan/database/network; JSON syntax and local shape checks, not an external rich-results validator.','rows':rows},ensure_ascii=False,indent=2))
    print(f'{len(rows)} URL-language responses and JSON-LD checked; sitemap {len(root)} URLs.')

if __name__=='__main__': asyncio.run(capture())
