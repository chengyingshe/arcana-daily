import os
import hashlib, json, subprocess
from pathlib import Path
repo = Path(__file__).resolve().parents[2]
out = Path(os.environ.get('V2104_EVIDENCE', '/home/ubuntu/tarot-v2104-evidence'))

def blob(path, name):
    data = path.read_bytes()
    return dict(path=name, bytes=len(data), sha256=hashlib.sha256(data).hexdigest())

tracked = subprocess.check_output(['git','ls-files','-z'], cwd=repo).decode().split('\0')[:-1]
dist = repo / 'frontend/dist'
paths = sorted(set(tracked) | {'frontend/src/site-chrome.json'} | {str(p.relative_to(repo)) for p in dist.rglob('*') if p.is_file()})
files = [blob(repo / p, p) for p in paths]
served = [blob(p, '/' + p.relative_to(dist).as_posix()) for p in sorted((dist / 'assets').iterdir()) if p.suffix in ('.js', '.css')]
assert served and {Path(r['path']).suffix for r in served} == {'.css','.js'}
fp = hashlib.sha256(''.join(f'{r["path"]}\0{r["sha256"]}\n' for r in files).encode()).hexdigest()
manifest = dict(head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=repo,text=True).strip(), fingerprint=fp, scope='v2.10.4 hotfix 127.0.0.1:4214', served=served, files=files)
(out/'candidate-build.json').write_text(json.dumps(manifest, indent=2)+'\n')
