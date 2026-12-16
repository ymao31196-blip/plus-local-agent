"""P10 source-only regression; no real Office, browser, QMD or package calls."""
import asyncio
import json
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from capabilities.capability_broker import CapabilityBroker, _semantic_result_status
from capabilities.capability_models import CapabilityDescriptor
from capabilities.capability_registry import CapabilityRegistry
from capabilities.office_transfer_cache import OfficeTransferCache, CACHE_TOOLS
from test_wps_windows_bridge_contract import stack, SOURCE

ROOT = Path(__file__).resolve().parents[1]
PUT = "office.wps_cache_data"
GET = "office.wps_get_cached_data"
LIST = "office.wps_list_cache"
CLEAR = "office.wps_clear_cache"


def test_cache_isolation_lifecycle_and_copy():
    cache = OfficeTransferCache()
    original = {"value": [0, False, ""]}
    a = cache.execute(PUT, {"key":"same", "data":original, "appType":"et"})["cache_id"]
    b = cache.execute(PUT, {"key":"same", "data":{"other":True}})["cache_id"]
    assert a != b
    original["value"].append(7)
    read = cache.execute(GET, {"cache_id":a, "key":"same"})
    assert read["data"] == {"value":[0, False, ""]}
    read["data"]["value"].append(8)
    assert cache.execute(GET, {"cache_id":a, "key":"same"})["data"] == {"value":[0, False, ""]}
    assert cache.execute(GET, {"cache_id":b, "key":"same"})["data"] == {"other":True}
    assert cache.execute(LIST, {"cache_id":a})["count"] == 1
    assert cache.execute(CLEAR, {"cache_id":a, "key":"same"})["removed"]
    assert cache.execute(LIST, {"cache_id":a})["count"] == 0
    assert cache.execute(CLEAR, {"cache_id":b})["removed_scope"]
    with pytest.raises(ValueError, match="unknown or expired"):
        cache.execute(GET, {"cache_id":b, "key":"same"})


@pytest.mark.parametrize("tool,args",[
    (GET,{"key":"same"}), (LIST,{}), (CLEAR,{}),
    (CLEAR,{"cache_id":"x"*43}), (PUT,{"cache_id":"z"*43,"key":"x","data":{}}),
    (PUT,{"key":"","data":{}}), (PUT,{"key":"k"*129,"data":{}}),
    (PUT,{"key":"x","data":{"bad":float("nan")}}),
    (PUT,{"key":"x","data":[]}),
])
def test_cache_rejects_missing_scope_and_bad_inputs(tool,args):
    c = OfficeTransferCache()
    with pytest.raises(ValueError):
        c.execute(tool,args)
    assert not c._scopes


def test_cache_expiry_restart_capacity_and_atomic_replace(monkeypatch):
    now=[100.]
    c=OfficeTransferCache(lambda:now[0])
    monkeypatch.setattr(c,"MAX_SCOPE_BYTES",32)
    monkeypatch.setattr(c,"MAX_ENTRIES",1)
    monkeypatch.setattr(c,"MAX_SCOPES",1)
    a=c.execute(PUT,{"key":"one","data":{"x":1}})["cache_id"]
    with pytest.raises(ValueError,match="capacity"):
        c.execute(PUT,{"key":"one","data":{}})
    with pytest.raises(ValueError,match="capacity"):
        c.execute(PUT,{"cache_id":a,"key":"two","data":{}})
    with pytest.raises(ValueError,match="capacity"):
        c.execute(PUT,{"cache_id":a,"key":"one","data":{"x":"v"*100}})
    assert c.execute(GET,{"cache_id":a,"key":"one"})["data"]=={"x":1}
    assert c.execute(PUT,{"cache_id":a,"key":"one","data":{"x":2}})["replaced"]
    with pytest.raises(ValueError,match="unknown or expired"):
        OfficeTransferCache().execute(GET,{"cache_id":a,"key":"one"})
    now[0]+=c.TTL_SECONDS
    with pytest.raises(ValueError,match="unknown or expired"):
        c.execute(GET,{"cache_id":a,"key":"one"})
    assert c.execute(PUT,{"key":"one","data":{}})["cache_id"]!=a


def _broker(scoped=True):
    registry=CapabilityRegistry()
    descs=[]
    for cid in CACHE_TOOLS:
        props={"key":{"type":"string"},"data":{"type":"object"}}
        if scoped:props["cache_id"]={"type":"string"}
        required=["key","data"] if cid==PUT else (["cache_id"] if scoped else [])
        if cid==GET:required+=["key"]
        descs.append(CapabilityDescriptor(id=cid,provider_id="office",remote_name=cid.split(".")[1],
            title=cid,description="isolated cache fixture",input_schema={"type":"object","properties":props,"required":required},
            risk_level="write_local" if cid in (PUT,CLEAR) else "read"))
    registry.register_provider("office",descs)
    class ForbiddenClient:
        async def call_tool(self,*args):raise AssertionError("must not invoke ephemeral subprocess cache")
    return CapabilityBroker(registry,ForbiddenClient())


def test_broker_cache_dispatch_and_runtime_scope():
    async def run():
        b=_broker()
        put=await b.invoke(PUT,{"key":"x","data":{"v":0}})
        token=put["data"]["cache_id"]
        assert put["meta"]["runtime_transfer_cache"]
        read=await b.invoke(GET,{"key":"x","cache_id":token})
        assert read["data"]["data"]=={"v":0}
        with pytest.raises(ValueError):
            await b.invoke(CLEAR,{})
        with pytest.raises(ValueError,match="unknown or expired"):
            await _broker().invoke(GET,{"key":"x","cache_id":token})
        with pytest.raises(ValueError,match="updated scoped provider"):
            await _broker(False).invoke(PUT,{"key":"x","data":{}})
    asyncio.run(run())


def norm(cap,content,err=False):
    result=SimpleNamespace(content=content,data=None,structured_content=None,meta=None,is_error=err)
    desc={"provider_id":cap.split(".")[0],"remote_name":cap.split(".")[1]}
    return CapabilityBroker._normalize_plain_result(desc,cap,result)


@pytest.mark.parametrize("control,skipped",[("Errors:\nfile failed",0),("[SKIPPED: big.md - too large]",1)])
def test_qmd_partial_controls_not_false_success(control,skipped):
    content=[{"type":"text","text":control},{"type":"resource","resource":{"text":"valid body"}}]
    r=norm("qmd-pilot.multi_get",content)
    assert _semantic_result_status(r)=="partial" and r["data"]["retrieved_count"]==1
    assert r["data"]["skipped_count"]==skipped and len(r["content"])==2


def test_qmd_resource_body_and_out_of_scope_are_not_errors():
    c=[{"type":"resource","resource":{"text":"Errors:\n[SKIPPED: example]"}}]
    assert _semantic_result_status(norm("qmd-pilot.multi_get",c))=="completed"
    assert _semantic_result_status(norm("qmd-pilot.get",[{"type":"text","text":"Errors:\nexample"}]))=="completed"


@pytest.mark.parametrize("name",["open_drawio_xml","open_drawio_csv","open_drawio_mermaid"])
def test_drawio_open_never_claims_browser_render_verified(name):
    cap="drawio-official-mcp."+name
    url="https://app.diagrams.net/#Rabc"
    r=norm(cap,[{"type":"text","text":"Draw.io Editor URL:\n"+url+"\n\nThe diagram has been opened in your default browser.\n\nNOTE: fixture"}])
    assert _semantic_result_status(r)=="indeterminate"
    assert r["data"]["editor_url"]==url and r["data"]["retry_safe"] is False
    assert "actual editor opening/rendering not verified" in r["content"][0]["text"]
    assert "NOTE: fixture" in r["content"][0]["text"]
    assert _semantic_result_status(norm(cap,[{"type":"text","text":"Error: test"}],True))=="failed"


def test_wps_legacy_schemas_targets_raw_dispatch(stack):
    node=shutil.which("node")
    ts=SOURCE/"wps-office-mcp/node_modules/typescript"
    if not node or not ts.exists():pytest.skip("Node or TypeScript unavailable")
    target=stack/"wps-office-mcp/src/client/office-target.ts"
    js=r"""
const assert=require('assert/strict'),fs=require('fs'),Module=require('module'),ts=require(process.argv[1]);
const file=process.argv[2],mod=new Module(file);
mod._compile(ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,file);
const api=mod.exports;
(async()=>{
  assert.equal(process.platform,'win32');
  const names=['wps_get_active_workbook','wps_get_active_document','wps_get_active_presentation','wps_get_cell_value','wps_set_cell_value','wps_insert_text','wps_execute_method'];
  for(const name of names){
    const def=api.officeTargetDefinition({name,description:'fixture',inputSchema:{type:'object',properties:{},required:[]}});
    assert.equal(def.inputSchema.properties.targetDocument.type,'string');
    if(name==='wps_insert_text')assert.deepEqual(def.inputSchema.properties.position.enum,['cursor','start','end']);
    if(name==='wps_execute_method')assert(def.inputSchema.required.includes('appType'));
    else {
      const args={targetDocument:'D:\\sample.docx'};
      if(name==='wps_get_cell_value'||name==='wps_set_cell_value')Object.assign(args,{sheet:'Sheet1',row:1,col:1,value:'x'});
      const result=await api.withOfficeTarget(name,args,async()=>{
        assert.deepEqual(api.applyOfficeTarget({}),{targetDocument:'D:\\sample.docx'});
        api.recordOfficeTarget({target:{appType:'word',name:'sample.docx',path:'D:\\sample.docx'}});
        return {success:true,content:[]};
      });
      assert.match(result.content[0].text,/Office target/);
    }
  }
  for(const name of ['wps_cache_data','wps_get_cached_data','wps_list_cache','wps_clear_cache']){
    const def=api.officeTargetDefinition({name,description:'fixture',inputSchema:{type:'object',properties:{},required:[]}});
    assert.equal(def.inputSchema.properties.cache_id.type,'string');
    assert.equal(def.inputSchema.required.includes('cache_id'),name!=='wps_cache_data');
    await assert.rejects(api.withOfficeTarget(name,{},async()=>{throw Error('unexpected dispatch')}),/runtime scoped/);
  }
  for (const args of [{sheet:1,row:1,col:1},{sheet:'Sheet1',row:0,col:1},{sheet:'Sheet1',row:1.5,col:1}]) {
    await assert.rejects(api.withOfficeTarget('wps_get_cell_value',args,async()=>{throw Error('unexpected dispatch')}),/worksheet name/);
  }
  await assert.rejects(api.withOfficeTarget('wps_insert_text',{position:0},async()=>{throw Error('unexpected dispatch')}),/position/);
  for(const args of [
    {method:'setCellValue',appType:'wpp',targetDocument:'x'},
    {method:'setCellValue',appType:'et'},
    {method:'setCellValue',appType:'et',targetDocument:'x',params:{targetDocument:'y'}},
    {method:'setCellValue',appType:'et',targetDocument:'x',params:{appType:'ppt'}},
    {method:'notAnAction',appType:'et',targetDocument:'x'},
    {method:'getActiveWorkbook'}, {method:'getActiveWorkbook',appType:'constructor'},
  ]) assert.throws(()=>api.rawWindowsRequest(args));
  const raw=api.rawWindowsRequest({method:'findReplace',appType:'et',params:{targetDocument:'x',appType:'et'}});
  assert.equal(raw.method,'findReplaceExcel');assert.equal(raw.params.appType,'excel');
  assert.equal(raw.selector,'x');
  assert.equal(api.rawWindowsRequest({method:'getActivePresentation',appType:'wpp'}).app,'ppt');
  await api.withOfficeTarget('wps_execute_method',{method:'setCellValue',appType:'et',targetDocument:'x'},async()=>{
    assert.deepEqual(api.applyOfficeTarget({}),{targetDocument:'x',appType:'excel'});
    return {success:true,content:[]};
  });
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    r=subprocess.run([node,"-e",js,str(ts),str(target)],capture_output=True,text=True,timeout=20)
    assert r.returncode==0,r.stderr


def test_qmd_pilot_config_shadow_and_literal_args(tmp_path):
    node=shutil.which("node")
    if not node:pytest.skip("Node unavailable")
    config=tmp_path/".qmd";config.mkdir()
    (config/"index.yml").write_text("fixture",encoding="utf-8")
    js=r"""
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {writeFileSync,unlinkSync} from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import {parseArgs} from 'node:util';
const {validatePilotConfig,buildPilotArgs}=await import(pathToFileURL(process.argv[1]).href);
const root=process.argv[2];
const good=new Set([createHash('sha256').update('fixture').digest('hex')]);
validatePilotConfig(root,good);
const shadow=path.join(root,'.qmd','index.yaml');
writeFileSync(shadow,'unreviewed');
assert.throws(()=>validatePilotConfig(root,good),/shadows/);
unlinkSync(shadow);
assert.throws(()=>validatePilotConfig(root,new Set()),/changed/);
for(const query of ['--help','--index','-term','normal words']){
  const a=buildPilotArgs('test.js','search',query);
  const parsed=parseArgs({args:a.slice(1),options:{json:{type:'boolean'},n:{type:'string'},help:{type:'boolean'},index:{type:'string'}},allowPositionals:true,strict:false});
  assert.deepEqual(parsed.positionals,['search',query]);assert.equal(parsed.values.help,undefined);
  assert.equal(parsed.values.index,undefined);
}
assert.throws(()=>buildPilotArgs('test.js','search',''));
assert.throws(()=>buildPilotArgs('test.js','update','unexpected'));
"""
    r=subprocess.run([node,"--input-type=module","-e",js,str(ROOT/"scripts/qmd_pilot_contract.mjs"),str(tmp_path)],capture_output=True,text=True,timeout=20)
    assert r.returncode==0,r.stderr


def test_wps_legacy_handlers_return_real_readback(stack):
    node=shutil.which("node")
    ts=SOURCE/"wps-office-mcp/node_modules/typescript"
    if not node or not ts.exists():pytest.skip("Node or TypeScript unavailable")
    server=stack/"wps-office-mcp/src/server/mcp-server.ts"
    js=r"""
const assert=require('assert/strict'),fs=require('fs'),Module=require('module'),ts=require(process.argv[1]);
const file=process.argv[2],mod=new Module(file);
const handlers=new Map(), registry={register(def,h){handlers.set(def.name,h)},size:0};
let response={success:true,data:{value:'001'}};
const client={checkConnection:async()=>true,getStatus:()=>({connected:true}),invokeAction:async()=>response};
const log={debug(){},info(){},warn(){},error(){}};
const fake={
  '@modelcontextprotocol/sdk/server/index.js':{Server:class {setRequestHandler(){}}},
  '@modelcontextprotocol/sdk/server/stdio.js':{StdioServerTransport:class{}},
  '@modelcontextprotocol/sdk/types.js':{CallToolRequestSchema:{},ListToolsRequestSchema:{},McpError:{}},
  './tool-registry':{toolRegistry:registry,ToolRegistry:{}},
  '../client/wps-client':{wpsClient:client},
  '../client/office-target':{rawWindowsRequest:()=>{throw Error('not involved')}},
  '../types/tools':{ToolCategory:{COMMON:'common',DOCUMENT:'document',SPREADSHEET:'spreadsheet',PRESENTATION:'presentation'}},
  '../tools':{allTools:[]},
  '../utils/logger':{createChildLogger:()=>log},
  '../utils/error':{McpError:class extends Error{}}
};
const orig=mod.require.bind(mod);mod.require=id=>Object.hasOwn(fake,id)?fake[id]:orig(id);
mod._compile(ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,file);
(async()=>{
  const srv=new mod.exports.WpsMcpServer();srv.registerBuiltinTools();
  const call=async(name,args)=>{const r=await handlers.get(name)(args);return [r.success,JSON.parse(r.content[0].text)]};
  let [success,data]=await call('wps_check_connection',{});
  assert(success);assert(data.bridgeReachable);assert.equal(data.officeConnectionVerified,false);
  [success,data]=await call('wps_set_cell_value',{sheet:'S',row:1,col:1,value:'001'});
  assert(success);assert(data.readback_verified);
  response={success:true,data:{value:1}};
  [success,data]=await call('wps_set_cell_value',{sheet:'S',row:1,col:1,value:'001'});
  assert.equal(success,false);assert.equal(data.readback_verified,false);assert.equal(data.status,'indeterminate');assert.equal(data.retry_safe,false);
  assert.equal(data.data.value,1);
  response={success:true,data:{value:null}};
  [success,data]=await call('wps_get_cell_value',{sheet:'S',row:1,col:1});
  assert(success);assert.equal(data.value,null);
  response={success:true,data:{}};
  await assert.rejects(call('wps_get_cell_value',{sheet:'S',row:1,col:1}),/missing value/);
  await assert.rejects(call('wps_set_cell_value',{sheet:'S',row:1,col:1,value:'x'}),/inspect before retry/);
  response={success:true,data:{position:'start',textLength:1}};
  [success,data]=await call('wps_insert_text',{text:'x',position:'start'});
  assert(success);assert.equal(data.readback_verified,false);
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    r=subprocess.run([node,"-e",js,str(ts),str(server)],capture_output=True,text=True,timeout=20)
    assert r.returncode==0,r.stderr
