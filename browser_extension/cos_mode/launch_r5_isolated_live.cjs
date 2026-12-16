// Manual real-account test only; no login, navigation or send automation.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require('../../.provider_envs/browser/node_modules/playwright');
const [root,chrome]=process.argv.slice(2),profile=path.join(root,'profile'),ext=path.join(root,'extension');
assert.ok(!fs.existsSync(profile),'Do not reuse an existing browser profile');
const m=JSON.parse(fs.readFileSync(path.join(ext,'manifest.json'),'utf8'));
assert.ok(!m.permissions.includes('nativeMessaging'));
assert.ok(!m.host_permissions.some(x=>x.includes('48765')));
(async()=>{
 let ctx;
 try{
  ctx=await chromium.launchPersistentContext(profile,{executablePath:chrome,headless:false,
   ignoreDefaultArgs:['--disable-extensions'],
   args:['--enable-unsafe-extension-debugging','--disable-default-apps','--disable-background-networking','--no-first-run']});
  const closed=new Promise(resolve=>ctx.once('close',resolve));
  const cdp=await ctx.browser().newBrowserCDPSession();
  const loaded=await cdp.send('Extensions.loadUnpacked',{path:ext});
  assert.equal(loaded.id,'idkmjhpfmbbhkopfhijahbigpdbfacea');
  const settings=await ctx.newPage();
  await settings.goto('chrome-extension://'+loaded.id+'/panel.html');
  // Read only, through the actual loaded panel -> MV3 worker -> isolated
  // Electron pairing. No synthetic model catalogue, saves or chat sends.
  const disclosure=settings.locator('#pla-mode-settings');
  await disclosure.locator('summary').click();
  const fields=settings.locator('#pla-ms-fields');
  for(let i=0;i<30&&await fields.isDisabled();i++){
   await settings.waitForTimeout(400);
   const load=settings.locator('#pla-ms-load');
   if(await load.isEnabled())await load.click();
  }
  assert.equal(await fields.isDisabled(),false,await settings.locator('#pla-ms-status').innerText());
  assert.equal(await settings.locator('#pla-ms-automaticApp').inputValue(),'none');
  console.log('PASS actual R5 extension loaded; authenticated mode settings read via isolated Electron; default app=none; native messaging disabled.');
  console.log('Manual test window ready. Open chatgpt.com yourself in the isolated window; do not select PLA app. Close ALL windows of this test profile to stop the isolated engine.');
  await closed;
 }finally{if(ctx)await ctx.close().catch(()=>{});}
})().catch(e=>{console.error(e);process.exitCode=1;});
