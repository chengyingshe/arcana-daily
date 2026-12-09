import React,{useEffect,useRef,useState} from 'react';

export const IMAGE_LABELS={zh:['图片加载中','图片暂不可用'],en:['Loading image','Image unavailable'],ja:['画像を読み込み中','画像を表示できません'],ko:['이미지 로딩 중','이미지를 사용할 수 없습니다'],es:['Cargando imagen','Imagen no disponible'],fr:['Chargement de l’image','Image indisponible'],de:['Bild wird geladen','Bild nicht verfügbar']};
const escape=value=>String(value).replace(/[<>&"']/g,c=>({'<':'&lt;','>':'&gt;','&':'&amp;','"':'&quot;',"'":'&apos;'}[c]));
function placeholder(label,title,width,height){
 const w=Number(width)||240,h=Number(height)||360,small=w<70;
 return 'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><rect width="100%" height="100%" rx="${Math.min(w/12,12)}" fill="#142039"/><rect x="${w*.06}" y="${h*.04}" width="${w*.88}" height="${h*.92}" rx="6" fill="none" stroke="#bd9b61"/><path d="M ${w*.5} ${h*.24} L ${w*.65} ${h*.4} L ${w*.5} ${h*.56} L ${w*.35} ${h*.4} Z" fill="none" stroke="#bd9b61"/>${small?'':`<text x="50%" y="70%" text-anchor="middle" fill="#f1dfb5" font-family="sans-serif" font-size="${Math.max(6,w*.055)}">${escape(label)}</text><text x="50%" y="81%" text-anchor="middle" fill="#f1dfb5" font-family="sans-serif" font-size="${Math.max(6,w*.05)}">${escape(String(title).slice(0,25))}</text>`}</svg>`);
}

// Keep the original img node and CSS selectors; never expose an undecodable source.
// An independent loader allows a late response to recover after the timeout fallback.
export function ResilientImage({src,alt='',width=240,height=360,lang,loading,onLoad,onError,...props}){
 const language=lang||document.documentElement.lang||new URLSearchParams(location.search).get('lang')||'en';
 const text=IMAGE_LABELS[language.split('-')[0]]||IMAGE_LABELS.en;
 const element=useRef(null);
 const [visible,setVisible]=useState(loading!=='lazy');
 useEffect(()=>{if(visible)return;const observer=new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting)){setVisible(true);observer.disconnect();}},{rootMargin:'300px'});if(element.current)observer.observe(element.current);return()=>observer.disconnect();},[visible]);
 const [state,setState]=useState({src,status:'loading'});
 const status=state.src===src?state.status:'loading';
 useEffect(()=>{
  if(!visible)return;
  let active=true;const image=new Image();
  if(props.fetchPriority)image.fetchPriority=props.fetchPriority;
  if(props.decoding)image.decoding=props.decoding;
  setState({src,status:'loading'});
  const timer=setTimeout(()=>{if(active)setState({src,status:'error'});},8000);
  const fail=()=>{clearTimeout(timer);if(active){setState({src,status:'error'});onError?.();}};
  image.onload=async()=>{
   // A load event alone is not a decode guarantee. Keep the safe placeholder
   // until decoding completes; the same eight-second deadline covers decoding.
   try{if(image.decode)await image.decode();if(!image.naturalWidth)throw new Error('Empty image');}
   catch{fail();return;}
   clearTimeout(timer);if(active)setState({src,status:'ready'});
  };
  image.onerror=fail;
  if(src)image.src=src;else image.onerror();
  return()=>{active=false;clearTimeout(timer);image.onload=null;image.onerror=null;};
 },[src,visible]);
 const message=text[status==='error'?1:0];
 return <img {...props} style={{aspectRatio:`${width} / ${height}`,objectFit:'cover',...props.style}} ref={element} width={width} height={height} loading={loading} data-image-state={status} src={status==='ready'?src:placeholder(message,alt,width,height)} alt={status==='ready'?alt:alt?`${alt} — ${message}`:''} onLoad={status==='ready'?onLoad:undefined} onError={()=>setState({src,status:'error'})}/>;
}
