// Private development child process. A parent supplies a fresh dedicated store
// and a single explicit port; never read CoS's existing appData or installed app.
const {app}=require('electron');
const fs=require('node:fs'),path=require('node:path');
const control=process.env.PLA_MODE_ENGINE_CONTROL;
const ready = value => {
  if(!control)return;
  const target=path.join(control,value.event+'.json');
  fs.writeFileSync(target+'.tmp',JSON.stringify(value),{flag:'wx'});fs.renameSync(target+'.tmp',target);
};
let engine, boot, stopRequested=false, stopping, failed=false;
async function stop(){
  stopRequested=true;
  if(!stopping)stopping=(async()=>{
    try{await boot?.catch(()=>{});await engine?.stopModeEngine();ready({event:'stopped'});app.exit(failed?1:0);}
    catch{ready({event:'shutdown_failed'});app.exit(1);}
  })();
  return stopping;
}
try{
  if(process.env.PLA_MODE_ENGINE_DEV!=='1')throw Error('development launch must be explicit');
  const raw=process.env.PLA_MODE_ENGINE_DATA, port=process.env.PLA_MODE_ENGINE_PORT;
  const owner=Number(process.env.PLA_MODE_ENGINE_PARENT);
  if(!control||!path.isAbsolute(control)||!fs.statSync(control).isDirectory()||!Number.isSafeInteger(owner)||owner<=0)throw Error('private owner channel is required');
  if(!raw||!path.isAbsolute(raw)||!['0','48765'].includes(port))throw Error('dedicated data and single port required');
  const data=path.resolve(raw), marker=path.join(data,'.pla-mode-engine-v1');
  fs.mkdirSync(data,{recursive:true});
  if(fs.realpathSync(data)!==data)throw Error('mode store must be a real path');
  const entries=fs.readdirSync(data);
  if(entries.length&&!entries.includes('.pla-mode-engine-v1'))throw Error('refusing non-mode-engine data directory');
  if(entries.includes('.pla-mode-engine-v1')&&(!fs.lstatSync(marker).isFile()||fs.readFileSync(marker,'utf8')!=='PLA MODE ENGINE 1\n'))throw Error('invalid mode store marker');
  if(!entries.length)fs.writeFileSync(marker,'PLA MODE ENGINE 1\n',{flag:'wx'});
  app.setName('PLA Mode Engine'); app.setPath('userData',data); app.setPath('sessionData',data); process.env.CLF_BRIDGE_PORTS=port;
  if(!app.requestSingleInstanceLock())throw Error('mode store is already owned');
  // Windows GUI Electron may not retain stdin/stdout pipes. A unique private
  // invocation directory is the lifecycle channel, not an HTTP control API.
  setInterval(()=>{
    if(fs.existsSync(path.join(control,'stop')))void stop();
    try{process.kill(owner,0);}catch{void stop();}
  },250);
  app.on('before-quit',event=>{event.preventDefault();void stop();});
  boot=app.whenReady().then(async()=>{
    if(stopRequested)return;
    engine=require('./engine.cjs');
    const result=await engine.startModeEngine();
    if(!stopRequested)ready({event:'ready',...result});
  });
  boot.catch(error=>{failed=true;ready({event:'startup_failed',reason:String(error?.message||error).slice(0,200)});void stop();});
}catch(error){ready({event:'startup_failed',reason:String(error?.message||error).slice(0,200)});app.exit(1);}
