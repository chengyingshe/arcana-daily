import pathlib,json,hashlib,re,sys
from start import D,H,note,write
R=D.parent.parent/"resume24"
label=sys.argv[1]; fp=json.loads((D/'candidate-build.json').read_text())['fingerprint']; read=lambda n:json.loads((D/n).read_text()); cases=json.loads((H/(label+'-cases.json')).read_text()); rows=read(label+'.json')
assert len(rows)==len({r['id'] for r in rows}) and all(r['fingerprint']==fp for r in rows)
expected={r['id'] for r in cases}; actual={r['id'] for r in rows}; assert actual<=expected
flip=[r for r in rows if r['source']=='flip-back']; expected_flip={c['id'] for c in cases if c['source']=='flip-back'}
manifest=[]; keep=set(); reps={}
for r in rows:
 if r.get('pass') is not True:continue
 for p in sorted((D/label).glob(r['id']+'-*.png')):
  role=p.stem[len(r['id'])+1:]; k=(r['source'],r['route'],r['width'],role); retain=k not in keep; keep.add(k)
  if retain and role=='face' and r['source']=='flip-back':reps.setdefault((r['route'],r['width']),[]).append(str(p.relative_to(D)))
  manifest.append(dict(file=str(p.relative_to(D)),sha256=hashlib.sha256(p.read_bytes()).hexdigest(),keep=retain))
write(label+'-pass-manifest.json',manifest)
for m in manifest:
 p=D/m['file']; assert hashlib.sha256(p.read_bytes()).hexdigest()==m['sha256'];
 if not m['keep']:p.unlink()
required={(c['route'],c['width']) for c in cases if c['source']=='flip-back'}
animOK=(not expected_flip or {r['id'] for r in flip}==expected_flip and all(r.get('flipAnimation',{}).get('pass') for r in flip) and all(reps.get(k) for k in required))
if expected_flip:write(label+'-flip-animation-acceptance.json',dict(fingerprint=fp,allPass=animOK,coverage=[dict(route=k[0],viewport=k[1],representatives=reps.get(k,[])) for k in sorted(required)],rows=[{k:r.get(k) for k in ('id','route','width','lang','flipAnimation','flipGeometry','flipLoading','flipReady','flipHoldProof','flipNetwork','pass','error')} for r in flip],visual='VISUAL-PENDING-MUSE'))
j=dict(fingerprint=fp,cases=len(cases),executed=sum(r['status']=='EXECUTED' for r in rows),passed=sum(r.get('pass') is True for r in rows),failed=sum(r['status']=='EXECUTED' and not r['pass'] for r in rows),na=sum(r['status']=='N/A' for r in rows),notExecuted=sum(r['status']=='NOT_EXECUTED' for r in rows)+len(expected-actual),timeouts=sum(bool(r.get('timeout')) or bool(re.search('timeout|timed out',r.get('error',''),re.I)) for r in rows),maxCLS=max((r['cls'] for r in rows if 'cls' in r),default=None),maxDisplacement=max((r['maxDisplacement'] for r in rows if 'maxDisplacement' in r),default=None),animationAccepted=animOK,failIds=[r['id'] for r in rows if not r['pass'] and r['status']!='N/A'],visual='VISUAL-PENDING-MUSE')
if label=='gap-16-mixed':
 old=R/'gap-16-mixed-summary.json'; first=json.loads(old.read_text()); assert first['fingerprint']==fp and (first['passed'],first['executed'],first['na'],first['failed'])==(68,72,28,4)
 j.update(attempt='attempt-02',previousSummary=str(old),previous=first,measurement='Only flip-back uses resume25 adjudicated loading-settled vs ready-settled rect+offset and independent animation acceptance; deck-back unchanged; independent timeout diagnostic excluded.')
cal=read('reveal-ruler-calibration.json')
unavailable=[{'id':r['id'],'reason':(r.get('revealGeometry') or {}).get('reason',r.get('error'))} for r in rows if r['status']=='MEASUREMENT-UNAVAILABLE']
reveal=[r for r in rows if r['source']=='reveal-face']; n_reveal=sum(c['source']=='reveal-face' for c in cases)
anim_ok=len(reveal)==n_reveal and all(r.get('revealAnimation',{}).get('pass') is True for r in reveal)
visual={}
for r in rows:
 for p in sorted((D/label).glob(r['id']+'-*.png')):
  key=(r['source'],r['route'],r['width']);visual.setdefault(key,[]).append(str(p.relative_to(D)))
visual_rows=[dict(source=k[0],route=k[1],width=k[2],files=v) for k,v in sorted(visual.items())]
missing_visual=sorted({(c['source'],c['route'],c['width']) for c in cases if any(r['id']==c['id'] and r['status']=='EXECUTED' for r in rows)}-set(visual))
j.update(unavailable=len(unavailable),unavailableRows=unavailable,measurement='Reveal-face only: loading-settled vs ready-settled at equal scrollY. Max ancestor offset dx/dy/dw/dh and viewport landmark rect dx/dy; transform rect diagnostic only; displacement <=4px, CLS <=0.1. Running phases are unavailable and retried. Flip-back prior adjudication; deck-back and non-animation unchanged.',calibration='reveal-ruler-calibration.json',rulerSHA256=cal['rulerSHA256'],animationAccepted=animOK and anim_ok,revealAnimation=dict(expected=n_reveal,accepted=sum(r.get('revealAnimation',{}).get('pass') is True for r in reveal),failedIds=[r['id'] for r in reveal if not r.get('revealAnimation',{}).get('pass')]),visualRepresentatives=visual_rows,missingVisualGroups=missing_visual)
if label=='gap-17-mixed':j.update(previousSummaries=['../resume26/attempts/gap-17-mixed-1796531420306438120/gap-17-mixed-summary.json','../resume26/gap-17-mixed-summary.json'])
j['ok']=j['passed']>0 and j['passed']+j['na']==j['cases'] and j['failed']==j['notExecuted']==j['timeouts']==0 and animOK and anim_ok and not unavailable and not missing_visual
write(label+'-summary.json',j)
assert (D/(label+'-summary.json')).exists() and (D/(label+'-pass-manifest.json')).exists()
if label=='gap-16-mixed':note(f'gap-16 并列：首跑 {old} 68/72 + 28 N/A + 4 FAIL；复跑 ../resume26/{label}-summary.json：{j["passed"]}/{j["executed"]} 执行通过 + {j["na"]} N/A + {j["failed"]} FAIL，未执行 {j["notExecuted"]}，CLS≤{j["maxCLS"]}，最大位移 {j["maxDisplacement"]}px；仅 flip-back 同相位，动画专项={animOK}（../resume26/{label}-flip-animation-acceptance.json）；deck-back 断言不变，诊断未计入。VISUAL-PENDING-MUSE；B OPEN。')
else:note(f'{label}: 已执行 {j["executed"]}，通过 {j["passed"]}，N/A {j["na"]}，失败 {j["failed"]}，不可量测 {j["unavailable"]}；动画 {j["revealAnimation"]}；{label}-summary.json；B OPEN。')
sys.exit(not j['ok'])
