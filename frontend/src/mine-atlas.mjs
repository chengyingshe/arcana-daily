export const LANGS=['zh','en','ja','ko','es','fr','de'];
export const RARITIES=['common','uncommon','rare','epic','legendary','hidden'];
export const GROUPS=[['major','majorArcana'],['wands','wandsSuit'],['cups','cupsSuit'],['swords','swordsSuit'],['pentacles','pentaclesSuit'],['hidden','hiddenGroup']];
export const cardName=(c,lang)=>c?.['name_'+lang]||c?.name_en||c?.name_zh||'';
export const cardKeywords=(c,lang)=>c?.['keywords_'+lang]||c?.keywords_en||c?.keywords_zh||[];
export const concealed=c=>!c.owned&&c.rarity==='hidden';
export function matchesCard(c,search,lang){
 const query=search.trim().toLocaleLowerCase(lang);
 return !query||[...LANGS.map(l=>cardName(c,l)),...LANGS.flatMap(l=>cardKeywords(c,l))].join(' ').toLocaleLowerCase(lang).includes(query);
}
function timestamp(c){const n=Date.parse(c.first_obtained_at);return Number.isFinite(n)?n:-Infinity}
const newest=(a,b)=>Number(!!b.owned)-Number(!!a.owned)||(a.owned&&b.owned?(timestamp(b)-timestamp(a)||0):0);
export const recentCards=cards=>cards.filter(c=>c.owned).sort(newest);
export function atlasGroups(cards,{status,rarity,search,sort,lang}){
 const grouped=new Map(GROUPS.map(([key,label])=>[key,{key,label,owned:0,total:0,cards:[]}]));
 for(const c of cards){
  const key=c.rarity==='hidden'?'hidden':c.arcana==='major'?'major':c.suit;
  const g=grouped.get(key)||grouped.get('hidden');
  g.total++; if(c.owned)g.owned++;
  if((status==='owned'&&!c.owned)||(status==='missing'&&c.owned)||(rarity&&c.rarity!==rarity))continue;
  if(search.trim()&&(concealed(c)||!matchesCard(c,search,lang)))continue;
  g.cards.push(c);
 }
 const collator=new Intl.Collator(lang);
 const byName=(a,b)=>collator.compare(concealed(a)?'':cardName(a,lang),concealed(b)?'':cardName(b,lang));
 for(const g of grouped.values()){
  if(sort==='recent')g.cards.sort(newest);
  if(sort==='name')g.cards.sort(byName);
  if(sort==='rarity')g.cards.sort((a,b)=>RARITIES.indexOf(b.rarity)-RARITIES.indexOf(a.rarity)||byName(a,b));
 }
 return [...grouped.values()].filter(g=>g.cards.length);
}
