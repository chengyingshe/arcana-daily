import os
import json,datetime
from pathlib import Path
H=Path(__file__).resolve().parent
D=Path(os.environ.get('V2104_EVIDENCE', '/home/ubuntu/tarot-v2104-evidence'))
EXPECTED=json.loads((D/'candidate-build.json').read_text())['fingerprint']
def now(): return datetime.datetime.now().astimezone().isoformat()
def write(name,data):
 p=D/name; tmp=p.with_suffix('.tmp'); tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n'); tmp.replace(p)
def note(msg):
 line=f'{datetime.datetime.now().astimezone().isoformat()} v2.10.4 resume2 {msg}\n'
 for p in (D/'progress.md',Path('/home/ubuntu/tarot-report-v2104.md')):
  with p.open('a') as f:f.write(line)
