const cards=require('/home/ubuntu/tarot-hotfix-v2104/data/cards.json').map(c=>({...c,image_url:'/assets/cards/'+c.slug+'.webp'}));const card=cards[0],job='00000000-0000-4000-8000-000000000020';
exports.fixture=(p,m,b)=>{
 if(p==='/api/me/collection'&&m==='GET')return {body:{items:[{id:job,kind:'daily',title_en:card.name_en,title_zh:card.name_zh,summary:'Fixture record',created_at:'2026-12-03T00:00:00Z',source:'web',image_url:card.image_url}]}};
 if(p==='/api/me/collection/daily/'+job&&m==='GET')return {body:{kind:'daily',card,created_at:'2026-12-03T00:00:00Z',source:'web'}};
 if(p==='/api/daily'&&m==='POST')return {body:{card}};
 if(p==='/api/reading/stream'&&m==='POST')return {contentType:'text/event-stream',body:`data: ${JSON.stringify({cards:b.type==='spread'?cards.slice(0,3):[card]})}\n\ndata: {"content":"Fixture reflection."}\n\ndata: [DONE]\n\n`};
 if(p==='/api/day-card'&&m==='POST')return {body:{job_id:job,guest_tries_remaining:2}};
 if(p==='/api/day-card/'+job)return {body:{status:'done',card_name_en:'Fixture',card_name_zh:'测试',archetype_slug:card.slug,image_url:card.image_url,reading:'Fixture reflection',reflection_question:'A question?'}};
 if(p==='/api/v1/analytics/events'&&m==='POST')return {status:202,body:{}};
 if(p==='/api/v1/analytics/stats/public')return {body:{total:987654}};
};
