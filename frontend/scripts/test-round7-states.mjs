import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {I18N_ROWS} from '../src/dictionaries.mjs';
const source=readFileSync(new URL('../src/main.jsx',import.meta.url),'utf8');
const css=readFileSync(new URL('../src/commercial.css',import.meta.url),'utf8');
test('admin search stays interactive during refresh and ignores obsolete responses',()=>{
 assert.ok(source.includes("inert={loading&&tab!=='users'?true:undefined}"));
 assert.ok(source.includes('function AdminTable({children,loading})'));
 assert.ok(source.includes('if(version!==loadVersion.current)return;setStats(summary)'));
 assert.ok(source.includes('if(version===loadVersion.current)setLoading(false)'));
});
test('all three boost controls paint localized busy text, not only aria-busy',()=>{
 for(const key of ['boostResonance','boostRare','boostGate']) {
  assert.ok(source.includes(`<span>{boostBusy?tr('organizing'):tr('${key}')}</span>`));
 }
 const row=I18N_ROWS.find(row=>row[0]==='organizing');
 assert.equal(row.length,8);
 for(const text of row.slice(1))assert.ok(typeof text==='string'&&text.trim());
});
test('expanded mobile header remains in flow rather than occluding scrolled content',()=>{
 assert.match(css,/@media\(max-width:760px\)\s*\{\s*\/\*[\s\S]*?\*\/\s*header:has\(nav\.open\)\s*\{\s*position:\s*relative;/);
});
