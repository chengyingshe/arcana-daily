import json, hashlib, os, sys
from start import D, H, EXPECTED, note, write
stage=sys.argv[1]; ledger=json.loads((H/'reveal-ruler-control-ledger.json').read_text()); rows=[]
for c in ledger:
 if stage=='calibration' and c['group']!='calibration':continue
 name=c['rulerControl']; ref=f'reveal-{c["group"]}/{c["id"]}.json'; p=D/ref
 r=json.loads(p.read_text()) if p.exists() else {}; g=r.get('revealGeometry',{}); assertions=r.get('assertions',{}); offsets=g.get('offsets',[]); max_offset=max((abs(v) for off in offsets for v in off.values()),default=None)
 correct={'positive':r.get('pass') is True,'layout-negative':g.get('status')=='FAIL' and max_offset is not None and max_offset>4 and r.get('reservationFixture',{}).get('fixture',{}).get('ratio')=='auto' and assertions.get('displacement') is False,'phase-negative':r.get('status')=='MEASUREMENT-UNAVAILABLE' and g.get('reason')=='running animation at capture' and bool(r.get('revealAfter',{}).get('running')) and r.get('pass') is False}[name]
 ok=r.get('fingerprint')==EXPECTED and assertions.get('revealNetwork') is True and correct and not r.get('error')
 rows.append(dict(id=c['id'],group=c['group'],control=name,route=c['route'],width=c['width'],lang=c['lang'],ok=ok,status=r.get('status'),passResult=r.get('pass'),geometry=g.get('status'),maxPx=g.get('maxPx'),maxOffsetPx=max_offset,running=r.get('revealAfter',{}).get('running'),assertions=assertions,error=r.get('error'),evidence=ref))
hashes={p:hashlib.sha256((H/p).read_bytes()).hexdigest() for p in ('reveal-ruler.cjs','mixed-sample-runner.cjs','mixed-gap.cjs','reveal-ruler-control-ledger.json')}
ok=bool(rows) and all(r['ok'] for r in rows)
name='reveal-ruler-calibration.json' if stage=='holdout' else 'reveal-calibration-stage1.json'
write(name,dict(fingerprint=EXPECTED,rulerSHA256=hashes['reveal-ruler.cjs'],hashes=hashes,calibration=['1944-zh','1952-fr','1936-en (/spread)'],holdout=['1948-en','1956-en'],rows=rows,complete=stage=='holdout',ok=ok))
note(f'{stage} 校准检查点：{sum(r["ok"] for r in rows)}/{len(rows)}；{name}；B OPEN。')
sys.exit(not ok)
