from pathlib import Path
from PIL import Image
import hashlib,json
from start import D,note,write
source=D/'nav-evidence'; out=D/'nav-side-by-side'; out.mkdir(exist_ok=False)
m=json.loads((source/'matrix.json').read_text()); fp=json.loads((D/'candidate-build.json').read_text())['fingerprint']; assert len(m)==280 and all(r['fingerprint']==fp and r['pass'] for r in m)
rows=[]
for width in (390,1440):
 matched=[r for r in m if r['lang']=='zh' and r['width']==width];home=next(r for r in matched if r['route']=='/')
 for row in matched:
  if row['route']=='/':continue
  a,b=[D/r['screenshot'] for r in (home,row)]; assert all(hashlib.sha256(p.read_bytes()).hexdigest()==r['sha256'] for p,r in zip((a,b),(home,row)))
  with Image.open(a) as left, Image.open(b) as right:
   pair=Image.new('RGB',(2*width,left.height)); pair.paste(left,(0,0)); pair.paste(right,(width,0)); f=out/b.name; pair.save(f)
  rows.append(dict(route=row['route'],width=width,file=str(f.relative_to(D)),sha256=hashlib.sha256(f.read_bytes()).hexdigest(),left=home['screenshot'],right=row['screenshot'],visual='VISUAL-PENDING-MUSE'))
write('navigation-pairs-index.json',dict(fingerprint=fp,rows=rows)); note(f'导航首页对照并排图 {len(rows)} 张；navigation-pairs-index.json；VISUAL-PENDING-MUSE。')
