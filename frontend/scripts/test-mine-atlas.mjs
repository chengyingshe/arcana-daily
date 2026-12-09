import assert from 'node:assert/strict';
import {atlasGroups,recentCards} from '../src/mine-atlas.mjs';
const base={arcana:'major',rarity:'common',owned:true};
const cards=[{...base,slug:'a',name_en:'Zulu',name_ja:'星',first_obtained_at:'2026-12-02T01:00:00+02:00'},
 {...base,slug:'b',name_en:'Beta',name_fr:'Bêta',rarity:'rare',first_obtained_at:'2026-12-01T23:30:00Z'},
 {...base,slug:'c',name_en:'Alpha',rarity:'rare',first_obtained_at:'2026-11-29'},
 {...base,slug:'d',name_en:'Delta',owned:false,keywords_de:['Freude']},
 {...base,slug:'h',name_en:'Secret',rarity:'hidden',owned:false},
 {slug:'w',arcana:'minor',suit:'wands',owned:true,rarity:'hidden',name_en:'Revealed'}];
const groups=(options={})=>atlasGroups(cards,{status:'',search:'',rarity:'',sort:'deck',lang:'en',...options});
const slugs=(options)=>groups(options).flatMap(g=>g.cards.map(c=>c.slug));
assert.deepEqual(slugs(),['a','b','c','d','h','w']);
assert.deepEqual(slugs({status:'owned',sort:'recent'}),['b','a','c','w']);
assert.deepEqual(slugs({sort:'recent'}),['b','a','c','d','w','h']);
assert.deepEqual(slugs({rarity:'rare',sort:'rarity'}),['c','b']);
assert.deepEqual(slugs({sort:'name'}),['c','b','d','a','h','w']);
assert.deepEqual(slugs({search:' BÊTA '}),['b']);
assert.deepEqual(slugs({search:'星'}),['a']);
assert.deepEqual(slugs({search:'freude',status:'missing'}),['d']);
assert.deepEqual(slugs({search:'Secret'}),[]);
assert.deepEqual(groups({search:'Beta'}).map(({key,owned,total})=>[key,owned,total]),[['major',3,4]]);
assert.deepEqual(recentCards(cards).map(c=>c.slug),['b','a','c','w']);
console.log('11 atlas logic assertions passed');
