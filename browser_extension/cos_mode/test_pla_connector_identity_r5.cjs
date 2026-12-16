// Exercise the actual staged functions, without native sends or a live browser.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const root=process.argv[2], A='asdk_app_6ac9118036f4819196b7908f6809c9fc', C='asdk_app_6b0943e0a6b08191bbe28882de74e66a';
const load=n=>fs.readFileSync(path.join(root,n),'utf8');
const slice=(s,a,b)=>{const i=s.indexOf(a),j=s.indexOf(b,i+a.length);assert.ok(i>=0&&j>i,`${a} / ${b}`);return s.slice(i,j)};
const plain=x=>JSON.parse(JSON.stringify(x));
const bg=vm.createContext({ownCoreApp:{appId:C,name:'Chat On Steroids Core'}});
vm.runInContext(slice(load('background.js'),'const PLA_CONNECTOR_ID =','/** The app\'s names,')+'\nglobalThis.api={cleanOwnCoreApp,plaConnectorIdentity};',bg);
assert.equal(bg.api.cleanOwnCoreApp(bg.ownCoreApp),null);
assert.deepEqual(plain(bg.api.plaConnectorIdentity().connectorApps),{core:[],desktop:[],plugins:[]});
bg.ownCoreApp={appId:A,name:'Renamed PLA'};
assert.equal(bg.api.plaConnectorIdentity().connectorNames.core,'Renamed PLA');
assert.equal(bg.api.plaConnectorIdentity().connectorApps.core[0].appId,A);
assert.equal(bg.api.cleanOwnCoreApp({appId:'asdk_app_fake',name:'PLA'}),null);
assert.equal(bg.api.cleanOwnCoreApp({appId:A,name:'bad\nname'}),null);

const fiber=vm.createContext({});
vm.runInContext(slice(load('fiber.js'),'  const PLAIN_APPS =','  /**\n   * The tool path at the very front')+'\nglobalThis.api={adoptAppIds,adoptAppNames,ownResult,ownRequestPath,ownServerName};',fiber);
const f=fiber.api;
f.adoptAppNames(['Chat On Steroids Core','Chat On Steroids Desktop','Chat On Steroids Plugins']);
f.adoptAppIds([{appId:C,surface:'core',name:'Chat On Steroids Core'}]);
assert.equal(f.ownServerName('Chat On Steroids Core'),null);
assert.equal(f.ownRequestPath('/Chat On Steroids Core/link_cos/read'),false);
assert.equal(f.ownResult({app:'PLA',resource:`/${C}/link_cos/read`}),false);
assert.equal(f.ownResult({app:'Renamed PLA',resource:`/${A}/link_pla/read`}),true);
f.adoptAppIds([{appId:A,surface:'core',name:'Renamed PLA'},{appId:C,surface:'core',name:'Chat On Steroids Core'}]);
assert.equal(f.ownServerName('Renamed_PLA'),'Renamed PLA');
assert.equal(f.ownRequestPath('/Renamed PLA/link_pla/read'),false); // no verified link alias
assert.equal(f.ownRequestPath(`/${A}/link_pla/read`),true);
assert.equal(f.ownRequestPath(`/${C}/link_cos/read`),false);
assert.equal(f.ownResult({app:'Renamed PLA',resource:`/${C}/link_cos/read`}),false);
f.adoptAppIds([]);assert.equal(f.ownServerName('Renamed PLA'),null);

const dom=vm.createContext({});
vm.runInContext(slice(load('chatgpt-dom.js'),'  const PLAIN_CONNECTORS =','  /** Multi-app Core enrollment:')+'\nglobalThis.api={setConnectorNames,setConnectorApps,connectorNames,connectorApps};',dom);
assert.equal(dom.api.setConnectorNames({core:'Chat On Steroids Core',desktop:'Chat On Steroids Desktop',plugins:'Chat On Steroids Plugins'}),false);
dom.api.setConnectorApps({core:[{appId:C,name:'Chat On Steroids Core'}]});
assert.deepEqual(plain(dom.api.connectorNames()),['','','']);
dom.api.setConnectorApps({core:[{appId:A,name:'Renamed PLA'},{appId:C,name:'Chat On Steroids Core'}],plugins:[{appId:A,name:'Other'}]});
assert.deepEqual(plain(dom.api.connectorNames()),['Renamed PLA','','']);
assert.equal(dom.api.connectorApps().length,1);

const msgs=[];const content=vm.createContext({PLA_CONNECTOR_ID:A,plaAutomaticCandidate:null,goalConfig:{automaticApp:'none'},corePluginList:true,reportedCorePlugin:null,knownOwnCore:{path:'app://'+C,name:'Chat On Steroids Core'},ask:async x=>{msgs.push(x);return {ok:true}}});
vm.runInContext(slice(load('content.js'),'  function reportCorePlugin() {','  /**\n   * Whether ordinary app-owned prompts')+'\nglobalThis.api={reportCorePlugin,currentCoreMention,currentPlaAutomaticMention,currentPluginsMention};',content);
assert.equal(content.api.currentCoreMention(),null);content.api.reportCorePlugin();assert.equal(msgs[0].missing,true);
content.plaAutomaticCandidate={path:'app://'+A,name:'Renamed PLA'};
assert.equal(content.api.currentCoreMention().path,'app://'+A);
assert.equal(content.api.currentPlaAutomaticMention(),null);
content.goalConfig.automaticApp='pla';assert.equal(content.api.currentPlaAutomaticMention().path,'app://'+A);
content.api.reportCorePlugin();assert.equal(msgs[1].appId,A);
assert.equal(content.api.currentPluginsMention(),null);
content.plaAutomaticCandidate=null;content.knownOwnCore={path:'app://'+A,name:'Renamed PLA'};
assert.equal(content.api.currentCoreMention(),null);content.corePluginList=false;
assert.equal(content.api.currentCoreMention().path,'app://'+A);
content.knownOwnCore={path:'app://'+C,name:'Chat On Steroids Core'};assert.equal(content.api.currentCoreMention(),null);
assert.ok(load('background.js').includes('...plaConnectorIdentity(),'));
assert.ok(load('background.js').includes('identity: plaConnectorIdentity()'));
console.log('PASS PLA-only identity projection, exact ID, rename, explicit foreign ID rejection, revocation, no CoS fallback, no automatic mention by default');
