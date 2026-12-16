/* Appended to an ignored copy of upstream bridge.test.ts, never upstream.
 * Reuses its real ephemeral HTTP server, temporary session/durable stores,
 * isolated Electron safeStorage shim and authenticated test request helper.
 * The model result is deterministic; no provider or ChatGPT login is used.
 */
it('PLA isolated peer: actual CoS worker and HTTP backend persist Goal/Loop/off', async () => {
  const path = await import('node:path');
  const { execFile } = await import('node:child_process');
  const { promisify } = await import('node:util');
  const script = process.env.PLA_COS_PEER_TEST_SCRIPT;
  if (!script || !process.env.PLA_COS_STAGE || !process.env.PLA_COS_PEER) {
    throw new Error('Expected isolated PLA test script and artifacts');
  }
  const port = bridgePort();
  expect(port).not.toBeNull();
  expect(port).toBeGreaterThanOrEqual(49152);
  expect(port).toBeLessThanOrEqual(65535);
  const a = '11111111-1111-4111-8111-111111111111';
  const b = '22222222-2222-4222-8222-222222222222';
  await pair();
  const cfg = getConfig();
  await saveConfig({ ...cfg, goal: { ...cfg.goal, enabled: false, mode: 'goal', backend: 'api', loopBackend: 'api' } });
  await setSecret('openRouterApiKey', 'sk-or-pla-isolated-fixture');
  for (const conversationId of [a,b]) {
    expect((await request('POST','/events',{body:{conversationId,events:[
      {kind:'user_message',time:Date.now(),text:'Synthetic isolated acceptance chat',messageId:'fixture-'+conversationId}
    ]}})).status).toBe(200);
  }
  // The user is explicitly setting a goal in an idle, recorded conversation.
  // Use a genuine canonical final, not the fabricated objective-* request id.
  const turnId='pla-fixture-completed-turn';
  expect((await request('POST','/events',{body:{conversationId:a,events:[
    {kind:'turn_start',time:Date.now(),turnId},
    {kind:'assistant_message',time:Date.now(),turnId,messageId:'pla-fixture-final',text:'Synthetic completed response.',
      state:'final',final:true,goalEligible:true,activeNow:true},
    {kind:'turn_end',time:Date.now(),turnId,outcome:'completed'}
  ]}})).status).toBe(200);
  const realFetch = globalThis.fetch;
  let providerCalls = 0;
  // No network request may leave this Node process during model judgment.
  globalThis.fetch = (async () => {
    providerCalls++;
    return Response.json({ choices: [{ message: { content: JSON.stringify({ action: 'continue', reply: 'Synthetic next step.' }) } }] });
  }) as typeof fetch;
  try {
    const {stdout,stderr} = await promisify(execFile)(process.execPath,[path.resolve(script)],{
      env:{...process.env, PLA_COS_TEST_BRIDGE_PORT:String(port)},timeout:60000,maxBuffer:1024*1024,
      windowsHide:true,
    });
    if(stderr.trim()) console.log('Chromium fixture:',stderr.trim());
    const summary = JSON.parse(stdout);
    const single = process.env.PLA_COS_SINGLE_TEST === '1';
    expect(summary).toMatchObject({realChromium:true,twoExtensions:!single,externalPeer:!single,monitorNamespace:single,actualBackendBridge:true,
      goal:true,loop:true,stop:true,objective:true,nativeSends:0,requests:6,production:false,
      draftResults:[expect.objectContaining({accepted:false,error:'chat_still_working'}),
        expect.objectContaining({accepted:true,terminalRequired:true,turn:turnId})]});
    // The original CoS backend, not the UI fixture, is the authority on
    // both stored goal text and per-chat enabled state.
    const state = await request('GET', '/activity?conversationId='+a);
    expect(state.status).toBe(200);
    expect(state.body.goal).toMatchObject({enabled:false,own:true,mode:'loop',objective:'完整目标测试'});
    const other = await request('GET', '/activity?conversationId='+b);
    expect(other.body.goal).toMatchObject({enabled:false,mode:'goal'});
    expect(getConfig().goal.enabled).toBe(false);
    expect(await readDurable('goal-switches')).toMatchObject({switches:expect.arrayContaining([
      expect.objectContaining({conversationId:a,enabled:false,mode:'loop'})
    ])});
    expect(await readDurable(GOAL_OBJECTIVES_STATE)).toMatchObject({objectives:expect.arrayContaining([
      expect.objectContaining({conversationId:a,objective:'完整目标测试'})
    ])});
    expect(providerCalls).toBeGreaterThan(0);
    console.log('PLA isolated peer acceptance:',JSON.stringify(summary));
  } finally {
    globalThis.fetch=realFetch;
    await setSecret('openRouterApiKey','');
  }
}, 90000);
