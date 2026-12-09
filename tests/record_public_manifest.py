"""Explicit editorial content-revision recorder; never run as a build hook.

Run after editing public content. Unchanged fingerprints retain their dates.
"""
import json
from datetime import datetime, timezone
from app.main import CARDS, ROOT
from app.web_public import PUBLIC_PATHS, archive_dates
from app.web_seo import content_fingerprint


def record():
    file=ROOT/'data/public_pages/manifest.json'
    existing=json.loads(file.read_text()) if file.exists() else {'version':1,'pages':{}}
    pages=existing['pages']
    now=datetime.now(timezone.utc).isoformat(timespec='seconds')
    paths=['/','/cards','/odds','/leaderboard','/connect','/privacy','/terms','/pricing',*PUBLIC_PATHS]
    paths += ['/cards/'+c['slug'] for c in CARDS]+['/today/'+str(d) for d in archive_dates()]
    changed=0
    for path in paths:
        fingerprint=content_fingerprint(ROOT,path)
        if pages.get(path,{}).get('sha256') != fingerprint:
            pages[path]={'sha256':fingerprint,'updated_at':now}
            changed+=1
    file.write_text(json.dumps(existing,ensure_ascii=False,indent=2)+'\n')
    print(f'Recorded {changed} content revisions; {len(paths)-changed} unchanged.')


if __name__=='__main__': record()
