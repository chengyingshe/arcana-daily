import React,{useCallback,useEffect,useMemo,useState} from 'react';
import {createPortal} from 'react-dom';
import {ResilientImage} from './resilient-image.jsx';
import {atlasGroups,cardName,concealed,RARITIES} from './mine-atlas.mjs';
import './mine-atlas.css';

const densityKey='mine-density';
function CardArt({card,lang,lazy=false}){
 const secret=concealed(card);
 return <div className={'atlas-art'+(!card.owned?' atlas-art-locked':'')}>
  {secret||!card.image_url?<div className="silhouette" aria-hidden="true"><span>?</span></div>:<ResilientImage lang={lang} loading={lazy?'lazy':undefined} decoding="async" src={card.image_url} alt="" width={lazy?240:360} height={lazy?360:540}/>}
 </div>;
}
function AtlasDialog({card,lang,tr,close,download}){
 useEffect(()=>{
  function key(e){if(e.key==='Escape'){e.preventDefault();close()}}
  document.addEventListener('keydown',key);
  const prior=document.body.style.overflow;document.body.style.overflow='hidden';
  return()=>{document.removeEventListener('keydown',key);document.body.style.overflow=prior};
 },[close]);
 const title=concealed(card)?'?':cardName(card,lang);
 const date=card.first_obtained_at?new Date(card.first_obtained_at):null;
 return <div className="modal atlas-modal" onClick={close}><section className="dialog atlas-dialog" onClick={e=>e.stopPropagation()}>
  <button type="button" aria-label={tr('close')} className="x" onClick={close}>×</button>
  <CardArt card={card} lang={lang}/><h2>{title}</h2><span className={'rarity '+card.rarity}>{tr('rarity_'+card.rarity)}</span>
  {card.owned?<><ul><li>{tr('obtainedCount',{n:card.count??0})}</li><li>{tr('foilCount',{n:card.foil_count??0})}</li><li>{tr('firstObtained',{date:date&&Number.isFinite(+date)?new Intl.DateTimeFormat(lang,{dateStyle:'medium'}).format(date):'—'})}</li></ul>
   <div className="atlas-actions"><button type="button" className="gold" onClick={()=>download(card.image_url)} disabled={!card.image_url}>{tr('download')}</button><a className="button" href={'/cards/'+encodeURIComponent(card.slug)+'?lang='+lang}>{tr('viewMeaning')}</a></div>
  </>:<><p>{tr('obtainHint')}</p><a className="button" href={'/?lang='+lang}>{tr('drawToObtain')}</a></>}
 </section></div>;
}
export function MineAtlas({cards,owned,lang,tr,download}){
 const defaultStatus=owned>0?'owned':'';
 const defaultSort=owned>0?'recent':'deck';
 const [status,setStatus]=useState(defaultStatus),[sort,setSort]=useState(defaultSort),[search,setSearch]=useState(''),[rarity,setRarity]=useState(''),[card,setCard]=useState(null);
 const [density,setDensity]=useState(()=>{try{return localStorage.getItem(densityKey)==='small'?'small':'large'}catch{return 'large'}});
 function changeDensity(value){setDensity(value);try{localStorage.setItem(densityKey,value)}catch{}}
 function reset(){setStatus(defaultStatus);setSort(defaultSort);setSearch('');setRarity('')}
 const close=useCallback(()=>setCard(null),[]);
 const groups=useMemo(()=>atlasGroups(cards,{status,sort,search,rarity,lang}),[cards,status,sort,search,rarity,lang]);
 return <section className="atlas mine-atlas" aria-labelledby="mine-atlas-title">
  <h2 id="mine-atlas-title">{tr('collectionCards')}</h2>
  <div className="atlas-toolbar">
   <input type="search" value={search} onChange={e=>setSearch(e.target.value)} placeholder={tr('searchCards')} aria-label={tr('searchCards')}/>
   <div className="board-tabs">{[['','atlasAll'],['owned','atlasOwned'],['missing','atlasMissing']].map(([value,label])=><button type="button" key={value} aria-pressed={status===value} className={status===value?'active':''} onClick={()=>setStatus(value)}>{tr(label)}</button>)}</div>
   <div className="filter-chips" aria-label={tr('sortRarity')} role="group">{['',...RARITIES].map(r=><button type="button" key={r} aria-pressed={r===rarity} className={'rarity '+r+(r===rarity?' active':'')} onClick={()=>setRarity(r)}>{tr(r?'rarity_'+r:'allRarities')}</button>)}</div>
   <div className="atlas-options"><select aria-label={tr('atlasSort')} value={sort} onChange={e=>setSort(e.target.value)}>{[['deck','sortDeck'],['recent','sortRecent'],['rarity','sortRarity'],['name','sortName']].map(([value,label])=><option key={value} value={value}>{tr(label)}</option>)}</select>
    <div className="atlas-density" role="group" aria-label={tr('atlasDensity')}>{[['large','gridLarge'],['small','gridSmall']].map(([value,label])=><button type="button" key={value} aria-pressed={density===value} onClick={()=>changeDensity(value)}>{tr(label)}</button>)}</div></div>
  </div>
  {!groups.length&&<section className="empty-state"><span aria-hidden="true">✦</span><h2>{tr('noResults')}</h2><button type="button" onClick={reset}>{tr('resetFilters')}</button></section>}
  <div className={'atlas-groups density-'+density}>{groups.map(g=><section className="atlas-group" key={g.key}>
   <div className="atlas-group-heading"><h3>{tr(g.label)}</h3><span>{tr('atlasProgress',{owned:g.owned,total:g.total})}</span><progress aria-label={tr(g.label)} max={g.total} value={g.owned}/></div>
   <div className="card-atlas">{g.cards.map(c=><button type="button" className={'atlas-card '+(c.owned?'owned':'locked')} key={c.slug} onClick={()=>setCard(c)} aria-haspopup="dialog">
    <CardArt card={c} lang={lang} lazy/><b>{concealed(c)?'?':cardName(c,lang)}</b><small className={'rarity '+c.rarity}>{tr('rarity_'+c.rarity)}{c.owned&&c.foil_count>0?' · ✦ '+c.foil_count:''}</small>
   </button>)}</div>
  </section>)}</div>
  {card&&createPortal(<AtlasDialog card={card} lang={lang} tr={tr} download={download} close={close}/>,document.body)}
 </section>;
}
