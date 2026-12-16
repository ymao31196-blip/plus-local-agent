// Test the real closed-shadow presentation construction on a synthetic blank page.
// No signed-in site, native host, or live extension calls.
const fs = require('node:fs'), path = require('node:path'), assert = require('node:assert/strict');
const { chromium } = require('../../.provider_envs/browser/node_modules/playwright');
const [candidate, parent] = process.argv.slice(2);
const read = (root, name) => fs.readFileSync(path.join(root, 'extension', name), 'utf8');
const widths = [1000,760,620,520,460,420,360,320,270,240,200];
const variants = [
  {name:'chat',mode:'chat'}, {name:'chat hidden status',mode:'chat',hidden:true},
  {name:'goal',mode:'goal'}, {name:'goal hidden status',mode:'goal',hidden:true},
  {name:'goal long status',mode:'goal',objective:'fixture',text:'正在等待较长的模式阶段说明并继续检查窗口布局是否正确'},
  {name:'loop',mode:'loop',timer:'计时 123:45:56'},
  {name:'plan cancel',mode:'chat',plan:true}, {name:'unavailable',mode:'chat',available:false},
  {name:'future control',mode:'goal',future:true}, {name:'future control with hidden status',mode:'chat',hidden:true,future:true},
  {name:'future long control',mode:'goal',future:true,long:true}
];

async function mount(page, dir) {
  await page.goto('about:blank');
  await page.setContent('<!doctype html><meta charset=utf-8><style>body{margin:0}#fixture{width:1000px;margin:auto}</style><div id=fixture></div>');
  await page.addScriptTag({content:read(dir,'mode_view.js')});
  const source=read(dir,'pla-view.js'), end=source.indexOf('  let modeMatched=false;');
  assert.ok(end>0);
  await page.addScriptTag({content:source.slice(0,end)+`
    host.hidden=false;host.dataset.placement='integrated';modeRow.hidden=false;
    document.getElementById('fixture').append(host);
    let state={};globalThis.PLA_COS_MODE_PORT={snapshot:()=>state};
    globalThis.layoutSample=(width,v,brief)=>{
      document.getElementById('fixture').style.width=width+'px';host.dataset.layout=brief?'brief':'full';
      state={available:v.available!==false,connected:v.available!==false,eligible:true,conversationId:'fixture',mode:v.mode,objective:v.objective||'',phase:'',reason:'',planAvailable:true};
      modeView.render();preview.hidden=!!v.hidden;
      if(v.text)preview.textContent=v.text;
      if(v.plan){modeAction.hidden=false;modeAction.textContent='取消计划预览';}
      taskTimer.textContent=v.timer||'计时 00:03';
      const group=root.querySelector('.mode-controls');
      group.querySelectorAll('[data-fixture-future]').forEach(e=>e.remove());
      if(v.future){
        const b=document.createElement('button');b.type='button';b.dataset.fixtureFuture='1';b.textContent=v.long?'未来新增的很长操作按钮abcdefghijklmnopqrstuvwxyz0123456789':'未来操作';
        group.append(b);
        const chip=document.createElement('span');chip.dataset.fixtureFuture='1';chip.textContent='附加状态';group.append(chip);
        const hidden=document.createElement('button');hidden.hidden=true;hidden.dataset.fixtureFuture='1';group.append(hidden);
      }
      const box=e=>{const r=e.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,height:r.height}};
      return {row:box(modeRow),group:box(group),previewInGroup:preview.parentElement===group,
        directChildren:[...modeRow.children].map(e=>e.className),options:box(options),
        items:[...group.children].filter(e=>!e.hidden).map(e=>({label:e.textContent,...box(e)}))};
    };
  })();`});
}

function verify(sample, label, variant) {
  const {row,group,items,options}=sample, eps=1.25;
  assert.ok(sample.previewInGroup,label+': state belongs to right region');
  assert.deepEqual(sample.directChildren,['mode-label','mode-options','mode-controls']);
  assert.ok(Math.abs(group.right-row.right)<=eps,label+': right boundary');
  assert.ok(group.left>=row.left-eps,label+': right region overflow');
  assert.ok(options.left>=row.left-eps && options.right<=row.right+eps,label+': left region overflow');
  const running=variant.available!==false&&['goal','loop'].includes(variant.mode);
  assert.equal(items.length,1+Number(!variant.hidden)+(running?2:variant.plan?1:0)+(variant.future?2:0),label+': visible count');
  const lines=[];
  for(const item of items){
    assert.ok(item.left>=row.left-eps&&item.right<=row.right+eps,label+': child overflow '+item.label);
    const mid=(item.top+item.bottom)/2;
    let line=lines.find(l=>Math.abs(l.mid-mid)<=eps);
    if(!line)lines.push(line={mid,items:[]});line.items.push(item);
  }
  for(const line of lines){
    assert.ok(Math.abs(Math.max(...line.items.map(i=>i.right))-row.right)<=eps,label+': every wrapped line flush right');
    for(let i=1;i<line.items.length;i++)assert.ok(line.items[i-1].right<=line.items[i].left+eps,label+': overlap');
  }
}

async function main(){
  const browser=await chromium.launch({executablePath:process.env.PLA_E2E_CHROME||'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',headless:true,args:['--host-resolver-rules=MAP * ~NOTFOUND','--disable-background-networking','--no-first-run']});
  try{
    const page=await browser.newPage({viewport:{width:1200,height:900}});
    await mount(page,parent);
    const old=await page.evaluate(()=>layoutSample(1000,{mode:'goal'},false));
    assert.equal(old.previewInGroup,false);console.log('PASS earlier special-case region excluded status');
    await mount(page,candidate);
    let total=0;
    for(const width of widths)for(const brief of [false,true])for(const variant of variants){
      const s=await page.evaluate(({width,variant,brief})=>layoutSample(width,variant,brief),{width,variant,brief});
      verify(s,`${width}px ${brief?'brief':'full'} ${variant.name}`,variant);total++;
    }
    console.log(`PASS ${total} Chromium layout/state combinations including generic added/removed controls`);
  }finally{await browser.close()}
}
main().catch(e=>{console.error(e);process.exitCode=1});
