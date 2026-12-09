import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
const source=fs.readFileSync(new URL('../src/main.jsx',import.meta.url),'utf8');
test('full policy and public reference routes use the retained server article',()=>{
 assert.match(source,/function Legal\(\)\{return <PublicArticle\/>\}/);
 for(const path of ['/today/archive','/odds','/privacy','/terms'])assert.ok(source.slice(source.indexOf('const publicArticlePaths'),source.indexOf('const isPublicArticle')).includes(`'${path}'`));
 assert.ok(source.includes("path==='/odds'?<PublicArticle/>"));
});
test('card detail loads localized long-form separately from the card catalogue',()=>{
 assert.ok(source.includes('<CardLongform slug={slug}/>'));
 assert.ok(source.includes("get(API+'/public-page?path='+encodeURIComponent('/cards/'+slug)+'&lang='+lang)"));
 assert.ok(source.includes('return()=>{active=false}},[slug,lang,attempt])'));
 assert.ok(source.includes('<ErrorCard onRetry={()=>setAttempt(n=>n+1)}/>'));
});
test('admin API errors have localized visible feedback',()=>{
 const admin=source.slice(source.indexOf('function AdminInner('),source.indexOf('function CardLongform('));
 assert.ok(admin.includes('setAdminError(friendlyError(error))'));
 assert.ok(admin.includes('<ErrorCard message={adminError} onRetry={load}'));
 const errorCard=source.slice(source.indexOf('function ErrorCard('),source.indexOf('function NotFound('));
 assert.ok(errorCard.includes('role="alert"'));
 assert.ok(errorCard.includes('onClick={onRetry'));
 assert.ok(!admin.includes('<td>{u.role}</td>'));
 assert.ok(!admin.includes("<td>{x.status||'active'}</td>"));
});
