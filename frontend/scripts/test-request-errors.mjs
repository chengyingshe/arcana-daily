import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {apiError,isLoginRequired,needsCrisisFallback,isProLimit} from '../src/request-errors.mjs';
import {CRISIS_UI} from '../src/dictionaries.mjs';

const source=readFileSync(new URL('../src/main.jsx',import.meta.url),'utf8');
const home=source.slice(source.indexOf('function Home('),source.indexOf('async function share(src='))+'return {draw,make}}';
function harness({failure,crisis=false,stream=false}={}) {
  const states=[],effects=[];
  const context={apiError,isLoginRequired,needsCrisisFallback,isProLimit,location:{pathname:'/spread'},localStorage:{getItem:()=>null},API:'/api',device:'test',today:()=> '2026-01-01',Intl,
    useMe:()=>[null],useBilling:()=>({}),useState:initial=>{const i=states.length;states.push(initial);return [i===8?'a normal day':i===9?'a normal question':initial,v=>{states[i]=v}]},useEffect:f=>effects.push(f),
    token:()=>'',tr:k=>k,get:async()=>({remaining:0,limit:3}),
    post:async()=>{if(failure)throw failure;return crisis?{crisis:true}:{card:{slug:'test'},job_id:'job'}},
    fetch:async()=>{if(failure)throw failure;return {ok:true,headers:{get:()=>null},body:{getReader:()=>({read:async()=>({done:false,value:new TextEncoder().encode('data: '+JSON.stringify(crisis?{crisis:true}:{error:{code:'LOGIN_REQUIRED',message:'Sign in'}})+'\n\n')}),cancel:async()=>{}})}}},TextDecoder};
  vm.createContext(context);
  const actions=vm.runInContext(home+';Home({lang:"en"})',context);
  // The first four hooks are presentation-only ritual state, not business state.
  return {actions,states:new Proxy(states,{get(target,key){return /^\d+$/.test(String(key))?target[Number(key)+4]:target[key]}})};
}
test('structured, nested and legacy errors retain message/code/status/data',()=>{
  for(const data of [{error:{code:'LOGIN_REQUIRED',message:'Sign in'}},{detail:{code:'LOGIN_REQUIRED',message:'Sign in'}},{code:'LOGIN_REQUIRED',message:'Sign in'}]) {
    const e=apiError(data,429);assert.equal(e.message,'Sign in');assert.equal(e.status,429);assert.equal(e.data,data);assert.ok(isLoginRequired(e));assert.equal(needsCrisisFallback(e,true),false);
  }
  assert.ok(isLoginRequired(apiError({detail:'guest_free_tries_exhausted'},429)));
});
test('screening failures are safe while business gates stay normal',()=>{
  for(const e of [new TypeError('Failed to fetch'),apiError({},500),apiError({error:{code:'CRISIS_SCREENING_FAILED'}},429)])assert.ok(needsCrisisFallback(e,true));
  assert.equal(needsCrisisFallback(apiError({code:'pro_required'},402),true),false);
  assert.equal(needsCrisisFallback(new Error('offline'),false),false);
});
for(const action of ['draw','make']) {
  test(`${action}: screening exception clears card, reading, result, job and opens crisis without backend copy`,async()=>{
    const {actions,states}=harness({failure:apiError({},500)});
    await actions[action]('spread');
    assert.equal(states[16],true);for(const i of [1,6,8])assert.equal(states[i],null);assert.equal(states[2],'');assert.equal(states[9],'');
  });
  test(`${action}: structured LOGIN_REQUIRED shows translated exhaustion and login`,async()=>{
    const {actions,states}=harness({failure:apiError({error:{code:'LOGIN_REQUIRED',message:'Sign in'}},429)});
    await actions[action]('spread');assert.equal(states[16],false);assert.equal(states[9],'exhausted');assert.equal(states[11],true);
  });
  test(`${action}: crisis true without content still opens crisis`,async()=>{
    const {actions,states}=harness({crisis:true});await actions[action]('spread');assert.equal(states[16],true);assert.equal(states[1],null);
  });
}
test('daily JSON crisis is terminal before stream',async()=>{const {actions,states}=harness({crisis:true});await actions.draw();assert.equal(states[16],true)});
test('SSE error objects use same login contract',async()=>{const {actions,states}=harness();await actions.draw('spread');assert.equal(states[9],'exhausted');assert.equal(states[11],true)});
test('seven local crisis translations and exclusive screen without cards or share',()=>{
  const copy=CRISIS_UI;
  assert.deepEqual(Object.keys(copy),['zh','en','ja','ko','es','fr','de']);
  for(const lang of Object.keys(copy)){assert.ok(copy[lang].title);assert.ok(copy[lang].body);assert.ok(copy[lang].resources.length)}
  assert.ok(copy.en.resources.some(x=>x[1]==='988'));
  assert.match(source,/if\(crisis\)return <CrisisScreen\/>/);
  const screen=source.slice(source.indexOf('function CrisisScreen()'),source.indexOf('\n',source.indexOf('function CrisisScreen()')));
  assert.doesNotMatch(screen,/<img|share\(|download/);
});
