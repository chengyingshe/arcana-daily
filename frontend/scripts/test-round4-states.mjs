import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {isProLimit} from '../src/request-errors.mjs';
import {I18N_ROWS} from '../src/dictionaries.mjs';
const source=readFileSync(new URL('../src/main.jsx',import.meta.url),'utf8');
const langs=['zh','en','ja','ko','es','fr','de'];
const friendly=source.slice(source.indexOf('function friendlyError('),source.indexOf('function displayName('));
test('HTTP errors have seven-language semantic feedback without server text leakage',()=>{
 for(const [i,lang] of langs.entries()){
  const dict=Object.fromEntries(I18N_ROWS.map(row=>[row[0],row[i+1]]));
  const context={isProLimit,tr:key=>dict[key]};vm.createContext(context);
  const fn=vm.runInContext(friendly+';friendlyError',context);
  for(const [status,key] of [[401,'loginFirst'],[403,'errorForbidden'],[404,'errorMissing'],[409,'errorConflict'],[422,'errorValidation'],[500,'errorServer']])assert.equal(fn({status,message:'sensitive upstream failure'}),dict[key],lang+status);
  assert.equal(fn(new TypeError('Failed to fetch')),dict.networkError);
 }
});
test('connect uses the revoked boolean emitted by the API',()=>{
 const c=source.slice(source.indexOf('function Connect('),source.indexOf('function AdminLogin('));
 assert.ok(c.includes('.some(k=>!k.revoked)'));assert.ok(!c.includes('revoked_at'));
 assert.ok(c.includes('onRetry={load}'));
});
test('authentication failure and pending states guard protected page children',()=>{
 const c=source.slice(source.indexOf('function Require('),source.indexOf('function Profile('));
 assert.ok(c.includes('if(auth.error)'));assert.ok(c.includes('if(auth.loading||!me)'));assert.ok(c.includes('onRetry={auth.retry}'));
});
test('discovery toggle uses backend status contract',()=>{
 assert.ok(source.includes("{status:x.status==='disabled'?'active':'disabled'}"));
 assert.ok(!source.includes("{active:x.status==='disabled'}"));
});
test('a truncated SSE stream is rejected instead of silently completing',()=>{
 assert.ok(source.includes("if(!streamComplete)throw apiError({code:'incomplete_response'},502)"));
 assert.ok(source.includes("if(v==='[DONE]'){streamComplete=true;setReadingDone(true)"));
});
