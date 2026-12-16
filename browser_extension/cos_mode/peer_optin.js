/* Explicit user consent, stored only in the CoS extension. */
(() => {
  'use strict';
  const box = document.getElementById('pla-peer-consent');
  const status = document.getElementById('pla-peer-status');
  document.getElementById('pla-peer-id').textContent = chrome.runtime.id;
  box.disabled = true;
  chrome.storage.local.get('plaModePeerEnabled').then(s => {
    box.checked = s.plaModePeerEnabled === true;
    box.disabled = false;
  }).catch(() => { status.textContent = 'Could not read setting'; });
  box.addEventListener('change', async event => {
    if (!event.isTrusted) return;
    box.disabled = true;
    try {
      await chrome.storage.local.set({plaModePeerEnabled:box.checked});
      status.textContent = box.checked ? 'PLA controls enabled' : 'PLA controls revoked';
    } catch { box.checked = false; status.textContent = 'Setting not confirmed'; }
    finally { box.disabled = false; }
  });
})();
