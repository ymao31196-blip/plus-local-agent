"""Optional UI-only receipt bridge for Browser Companion.

The receipt is random, expires quickly, and is never emitted in model-visible
tool content. The browser must associate the rendering frame with its route;
the Native Host independently verifies the receipt against the local ledger.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import secrets
import re

from runtime import conversation_activity as conversation

RECEIPT_KEY = "io.pla.browser_receipt"
RECEIPT_EVENT = "browser.pairing_receipt"
WIDGET_URI = "ui://pla/browser-pairing.html"
TOOL_META = {"ui": {"resourceUri": WIDGET_URI}, "openai/outputTemplate": WIDGET_URI}
WIDGET_TOOLS = frozenset({"capability_invoke", "diagnose_client"})


def widget_enabled() -> bool:
    """Only companion installations opt in; no config or credential is read."""
    override = os.environ.get("PLA_BROWSER_PAIRING_WIDGET")
    if override is not None:
        return override == "1"
    local = os.environ.get("LOCALAPPDATA")
    if os.name != "nt" or not local:
        return False
    install = Path(local) / "PLA Browser Companion"
    if not (install / "host" / "host-config.json").is_file():
        return False
    # The uninstall script preserves independent host files; only an active
    # registration opts in at Runtime startup, not leftover files.
    import winreg
    expected = os.path.normcase(str(install / "native-host.json"))
    for base in (r"Software\Google\Chrome\NativeMessagingHosts", r"Software\Microsoft\Edge\NativeMessagingHosts"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base + r"\io.pla.browser_companion") as key:
                value, _ = winreg.QueryValueEx(key, "")
                if isinstance(value, str) and os.path.normcase(value) == expected:
                    return True
        except OSError:
            continue
    return False


def attach_browser_receipt(result, identity, number, tool_name, *, call_id=None):
    """Best-effort telemetry; preserve the original tool result on any failure."""
    if tool_name not in WIDGET_TOOLS or not identity.get("available") or type(number) is not int or number <= 0:
        return result
    # FastMCP ToolResult retains structured content, content blocks and errors.
    if not hasattr(result, "meta"):
        return result
    try:
        receipt = secrets.token_hex(32)
        digest = hashlib.sha256(receipt.encode("ascii")).hexdigest()
        payload = {"conversation_number": number, "fingerprint": identity["fingerprint"]}
        # Only the middleware's generated ID links this UI receipt to the
        # start/finish pair. The reader verifies both independently.
        if isinstance(call_id, str) and re.fullmatch(r"[0-9a-f]{32}", call_id):
            payload["call_id"] = call_id
        conversation.EVENT_STORE.emit(
            RECEIPT_EVENT, source="browser_pairing", subject="ui_receipt",
            correlation_id=digest,
            payload=payload,
        )
        result.meta = {**(result.meta or {}), RECEIPT_KEY: receipt}
    except Exception:
        # Optional observation must never fail an actual MCP tool call.
        pass
    return result


# No network requests, storage, chat text or user credentials. The only
# cross-frame traffic is an explicit versioned challenge and opaque receipt.
WIDGET_HTML = r"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{margin:0;font:12px/1.4 system-ui,sans-serif;color:inherit;background:transparent}#status{padding:4px 8px;opacity:.78}</style>
<div id="status">PLA · 本地工具会话识别</div>
<script>
(() => {
  const key="io.pla.browser_receipt", origin="https://chatgpt.com";
  const tokenOk=x=>typeof x==="string"&&/^[0-9a-f]{64}$/.test(x);
  let receipt=null, finished=false, tries=0;
  const initId="pla-browser-pairing-init";
  function metadata(m){
    if(!m||typeof m!=="object")return null;
    for(const x of [m[key],m._meta?.[key],m.mcp_tool_result?._meta?.[key],
      m.call_tool_result?._meta?.[key],m.call_tool_result?.mcp_tool_result?._meta?.[key]]){
      if(tokenOk(x))return x;
    }
    return null;
  }
  function announce(){
    if(finished)return;
    receipt=metadata(window.openai?.toolResponseMetadata)||receipt;
    if(receipt)window.top.postMessage({type:"pla-browser-receipt-ready",protocol:1},origin);
  }
  window.addEventListener("message",event=>{
    const d=event.data;
    if(!d||typeof d!=="object")return;
    // Standard MCP Apps handshake; the host may proxy through its sandbox.
    if(event.source===window.parent&&d.jsonrpc==="2.0"){
      if(d.id===initId&&d.result){
        window.parent.postMessage({jsonrpc:"2.0",method:"ui/notifications/initialized"},"*");
      }
      if(d.method==="ui/notifications/tool-result"){
        receipt=metadata(d.params)||receipt;announce();
      }
    }
    if(event.source!==window.top||event.origin!==origin||d.protocol!==1)return;
    if(d.type==="pla-browser-receipt-challenge"&&tokenOk(d.nonce)&&receipt&&!finished)
      window.top.postMessage({type:"pla-browser-receipt-proof",protocol:1,nonce:d.nonce,receipt},origin);
    if(d.type==="pla-browser-receipt-accepted"){
      finished=true;receipt=null;clearInterval(timer);
      document.getElementById("status").textContent="PLA · 会话已匹配";
      // Minimize the additional rendering surface after a successful match.
      document.body.style.display="none";
      window.openai?.notifyIntrinsicHeight?.(1);
      window.parent.postMessage({jsonrpc:"2.0",method:"ui/notifications/size-changed",params:{width:1,height:1}},"*");
    }
  });
  window.addEventListener("openai:set_globals",announce);
  const timer=setInterval(()=>{if(++tries>120){clearInterval(timer);return;}announce();},500);
  // No receipt or sensitive data is sent to the parent via the standard
  // initialization channel. The private receipt goes only to chatgpt.com.
  window.parent.postMessage({jsonrpc:"2.0",id:initId,method:"ui/initialize",params:{
    protocolVersion:"2026-01-26",appInfo:{name:"PLA Browser Companion",version:"0.2.9"},appCapabilities:{}}},"*");
  announce();
})();
</script></html>"""
