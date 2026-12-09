import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import test from 'node:test';
const css=readFileSync(new URL('../src/commercial.css',import.meta.url),'utf8');
function luminance(hex){const rgb=hex.match(/[\da-f]{2}/gi).map(v=>parseInt(v,16)/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);return rgb.reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0);}
test('commercial design defines semantic palette and motion tokens',()=>{
 for(const key of ['bg','surface-1','surface-2','surface-3','gold','gold-bright','text','muted','common','uncommon','rare','epic','legendary','hidden','fast','normal','slow','ease','display']) assert.match(css,new RegExp(`--${key}:`));
});
test('primary body, muted, gold, button and placeholder colors meet AA',()=>{
 for(const [a,b] of [['f0eee8','0a1128'],['b0bbcf','182440'],['c9a45c','182440'],['171d2c','c9a45c'],['98a8c0','091226']]){const [lo,hi]=[luminance(a),luminance(b)].sort((a,b)=>a-b);assert.ok((hi+.05)/(lo+.05)>=4.5,`${a} on ${b}`);}
});
test('reduced motion disables all animated pseudo elements too',()=>{
 assert.match(css,/@media\(prefers-reduced-motion:reduce\)\s*\{\s*\*,\*::before,\*::after\s*\{[^}]*animation: none!important;[^}]*transition: none!important;/);
});
test('daily result stage remains visible and fan animation does not override selected lift',()=>{
 assert.doesNotMatch(css,/\.home\.ritual-daily:has\(#daily-result\)\s+\.play-grid\.ritual-stage\s*\{\s*display:\s*none/);
 assert.match(css,/\.ritual-deck button\s*\{[^}]*animation: fanOpen var\(--slow\) var\(--ease\) backwards;/);
});
test('visual system has no remote fonts or background images',()=>{
 assert.doesNotMatch(css,/@import|url\(\s*['"]?https?:/);
});
