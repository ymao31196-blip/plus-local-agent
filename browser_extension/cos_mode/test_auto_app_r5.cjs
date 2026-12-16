// Exact staged app identity observer + selection policy; no native Send.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const stage=process.argv[2];if(!stage)throw Error('Pass R5 dev stage');
const load=name=>fs.readFileSync(path.join(stage,'extension',name),'utf8');
const slice=(s,a,b)=>{const i=s.indexOf(a),j=s.indexOf(b,i+a.length);assert.ok(i>=0&&j>i);return s.slice(i,j);};
const usage=slice(load('usage.js'),'  const CORE_APP_NAME =','  async function inspect(response, observedAt, order)');
const content=slice(load('content.js'),'  function currentPlaAutomaticMention()','  function currentCoreMention()');
const A='asdk_app_6ac9118036f4819196b7908f6809c9fc',C='asdk_app_6b0943e0a6b08191bbe28882de74e66a';
const observed=[];
const context=vm.createContext({URL,TextDecoder,Response,Set,Map,setTimeout,clearTimeout,active:true,location:{origin:'https://chatgpt.com'},readers:new Set(),post:x=>observed.push(x)});
vm.runInContext(usage+'\nglobalThis.observe=inspectSystemHints;',context);
const row=(id,name)=>({system_hint:'plugin:'+id,name});
async function observe(rows,complete=true){
  const response=new Response(JSON.stringify({system_hints:rows}),{headers:{'content-type':'application/json'}});
  Object.defineProperty(response,'url',{value:'https://chatgpt.com/backend-api/system_hints'+(complete?'?mode=plugins':'')});
  await context.observe(response);return observed.at(-1);
}
(async()=>{
  let msg=await observe([row(C,'Chat On Steroids Core'),row('asdk_app_fake','PLA')]);
  assert.equal(msg.plaCandidate,null);
  msg=await observe([row(C,'Chat On Steroids Core'),row(A,'My actual renamed PLA')]);
  assert.equal(msg.plaCandidate.path,'app://'+A);assert.equal(msg.plaCandidate.name,'My actual renamed PLA');
  assert.equal(msg.candidates.length,1);
  const select=vm.createContext({goalConfig:{automaticApp:'none'},plaAutomaticCandidate:msg.plaCandidate});
  vm.runInContext(content+'\nglobalThis.choose=currentPlaAutomaticMention;',select);
  assert.equal(select.choose(),null);
  select.goalConfig={automaticApp:'pla'};assert.equal(select.choose().path,'app://'+A);
  msg=await observe([row(A,'PLA'),row(A,'Different label')]);assert.equal(msg.plaCandidate,null);
  select.plaAutomaticCandidate=msg.plaCandidate;assert.equal(select.choose(),null);
  msg=await observe([row(C,'Chat On Steroids Core')]);assert.equal(msg.plaCandidate,null);
  console.log('PASS default no attachment, exact observed PLA identity, rename, CoS separation, unrelated and ambiguous identities denied, revocation');
})().catch(e=>{console.error(e);process.exitCode=1;});
