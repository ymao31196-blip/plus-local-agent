"""Run against the actual frozen payload; writes isolated evidence, no credentials."""
import argparse
import asyncio
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import struct
import urllib.error
import urllib.request
import zlib

from fastmcp import Client


def _windows_process_ids(image_name):
    """Snapshot PIDs by image name without relying on a caller-supplied PID."""
    if os.name != 'nt':
        return set()
    tasklist = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'tasklist.exe'
    completed = subprocess.run([str(tasklist), '/FO', 'CSV', '/NH'], capture_output=True,
                                text=True, encoding='mbcs', errors='replace', timeout=10, check=False)
    if completed.returncode != 0:
        raise AssertionError(f'tasklist failed while verifying process-tree cleanup: {completed.stderr}')
    result = set()
    for row in csv.reader(io.StringIO(completed.stdout)):
        if len(row) >= 2 and row[0].casefold() == image_name.casefold():
            try:
                result.add(int(row[1].replace(',', '')))
            except ValueError:
                continue
    return result


def _wait_for_new_processes(image_name, before, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        current = _windows_process_ids(image_name) - before
        if current:
            return current
        time.sleep(.1)
    raise AssertionError(f'Host Shell did not start an observable {image_name} child process')


def _wait_for_processes_gone(image_name, pids, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not (_windows_process_ids(image_name) & set(pids)):
            return True
        time.sleep(.1)
    return False


async def exercise_ownership(port):
    """Use separate real MCP clients in an isolated packaged Manager instance."""
    from uuid import uuid4
    a_meta, b_meta = {"openai/session": "packaged-owner-A"}, {"openai/session": "packaged-owner-B"}
    rid = uuid4().hex
    endpoint = f"http://127.0.0.1:{port}/mcp"
    async with Client(endpoint, timeout=15) as a, Client(endpoint, timeout=15) as b:
        request = {"capability_id": "runtime.submit_task", "arguments": {
            "tool": "write_text", "arguments": {"path": "owner-fixture.txt", "content": "OWNER_A_ONLY"},
            "request_id": rid}}
        submitted = await a.call_tool("capability_invoke", request, meta=a_meta)
        assert not submitted.is_error and not submitted.data["is_error"], submitted
        for identity in (b_meta, None):
            for name, params in (("task_result", {"task_id": rid}),
                                 ("task_result", {"task_id": rid, "cursor": 0}),
                                 ("cancel_task", {"task_id": rid})):
                denied = await b.call_tool(name, params, meta=identity, raise_on_error=False)
                assert denied.data["error"]["type"] == "TaskNotFound", denied
            routed = await b.call_tool("capability_invoke", {"capability_id":"runtime.task_result",
                   "arguments":{"task_id":rid}}, meta=identity, raise_on_error=False)
            assert routed.data["data"]["error"]["type"] == "TaskNotFound", routed
        own = await a.call_tool("task_result", {"task_id": rid, "wait_seconds": 5}, meta=a_meta)
        assert own.data["status"] == "completed" and not own.data["cancel_requested"], own
        receipt = uuid4().hex
        ran = await a.call_tool("capability_invoke", {"capability_id":"runtime.run_process",
            "arguments":{"program":"python","args":["-c","print('FROZEN_OWNER_A_ONLY')"],"receipt_id":receipt}}, meta=a_meta)
        value = ran.data["data"]
        assert not ran.is_error and not ran.data["is_error"] and value["returncode"] == 0, ran
        assert value["runner"]["process_isolation"] == "separate_process", value
        runner_id = value["execution_request_id"]
        request = {"capability_id":"runtime.execution_runner_result","arguments":{"execution_request_id":runner_id}}
        for identity in (b_meta, None):
            denied = await b.call_tool("capability_invoke", request, meta=identity, raise_on_error=False)
            assert "PermissionError" in str(denied.data) or denied.is_error, denied
            assert "FROZEN_OWNER_A_ONLY" not in str(denied.data)
            denied = await b.call_tool("task_result", {"task_id":receipt}, meta=identity, raise_on_error=False)
            assert denied.data["error"]["type"] == "TaskNotFound", denied
        own_runner = await a.call_tool("capability_invoke", request, meta=a_meta)
        assert own_runner.data["data"]["status"] == "completed" and "FROZEN_OWNER_A_ONLY" in str(own_runner.data), own_runner
    return {"test":"frozen two-client task ownership and missing identity rejection", "status":"PASS", "task_id":rid,
            "sync_receipt_id":receipt,"runner_execution_request_id":runner_id}


async def exercise(port, browser=False, data=None):
    results = []
    async with Client(f'http://127.0.0.1:{port}/mcp', timeout=15) as client:
        native = {'read_text': 'core.read_text', 'write_text': 'core.write_text',
                  'replace_text': 'core.replace_text', 'run_process': 'runtime.run_process',
                  'apply_changeset': 'core.apply_changeset'}
        async def call(name, args):
            if name in native:
                value = await client.call_tool('capability_invoke', {'capability_id': native[name], 'arguments': args}, meta={"openai/session": "packaged-acceptance-fixture"})
                assert not value.is_error and not value.data['is_error'], (name, value)
                return value.data['data']
            value = await client.call_tool(name, args, meta={"openai/session": "packaged-acceptance-fixture"})
            assert not value.is_error, (name, value)
            return value.data
        tools = await client.list_tools()
        assert {tool.name for tool in tools} == {
            'basic_tool_schemas', 'capability_search', 'component_expand', 'capability_describe', 'capability_invoke',
            'provider_doctor', 'export_artifact', 'export_artifact_chunks',
            'task_result', 'cancel_task', 'diagnose_client',
        }
        basic = await call('basic_tool_schemas', {'names': ['read_text']})
        assert basic['capabilities'][0]['id'] == 'core.read_text'
        assert basic['capabilities'][0]['input_schema']['required'] == ['path']
        found = await call('capability_search', {'query': 'local files'})
        group = next(x for x in found['components'] if x['component_id'] == 'core.files')
        expanded = await call('component_expand', {'component_id': group['component_id'], 'expected_revision': found['registry_revision']})
        assert {'core.read_text', 'core.read_paths', 'core.write_text', 'core.apply_changeset'} <= {x['id'] for x in expanded['capabilities']}
        assert all('input_schema' not in x for x in expanded['capabilities'])
        filtered = await call('component_expand', {
            'component_id': group['component_id'], 'query': 'read text',
            'expected_revision': found['registry_revision'],
        })
        assert 'core.read_text' in {x['id'] for x in filtered['capabilities']}, filtered
        assert all(x.get('retrieval_method') == 'bm25' for x in filtered['capabilities'])
        results.append({'test': 'frozen component-internal BM25 query retrieval',
                        'status': 'PASS', 'matched_tools': len(filtered['capabilities'])})
        assert (await call('capability_describe', {'capability_id': 'core.read_text'}))['input_schema']['required'] == ['path']
        results.append({'test': 'frozen component-first MCP discovery', 'status': 'PASS', 'tool_count': len(tools)})
        await call('write_text', {'path': 'a.txt', 'content': 'first\n'})
        value = await call('read_text', {'path': 'a.txt'})
        assert 'first' in value['content']
        await call('replace_text', {'path': 'a.txt', 'old': 'first', 'new': 'second'})
        assert 'second' in (await call('read_text', {'path': 'a.txt'}))['content']
        results.append({'test': 'frozen file read/create/modify', 'status': 'PASS'})
        await call('write_text', {'root': 'approved', 'path': 'approved.txt', 'content': 'approved-one\n'})
        await call('replace_text', {'root': 'approved', 'path': 'approved.txt', 'old': 'approved-one', 'new': 'approved-two'})
        assert 'approved-two' in (await call('read_text', {'root': 'approved', 'path': 'approved.txt'}))['content']
        results.append({'test': 'frozen MCP file creation/read/modification in explicitly authorized external directory', 'status': 'PASS'})
        value = await call('run_process', {'program': 'python', 'args': ['-c', "print('PLA_PACKAGED_EXECUTION_OK')"]})
        assert value['returncode'] == 0 and 'PLA_PACKAGED_EXECUTION_OK' in value['stdout'], value
        results.append({'test': 'bundled Python controlled process', 'status': 'PASS', 'runner': value.get('runner')})
        value = await call('run_process', {'program': 'python', 'args': ['--version'], 'root': 'approved', 'backend': 'candidate_runner'})
        assert value['returncode'] == 0 and value['runner']['process_isolation'] == 'separate_process', value
        results.append({'test': 'frozen named-pipe execution runner', 'status': 'PASS'})
        await call('write_text', {'path': 'b.txt', 'content': 'before\n'})
        changes = []
        for path, before, after in [('a.txt', 'second', 'third'), ('b.txt', 'before', 'after')]:
            changes.append({'path': path, 'expected_sha256': hashlib.sha256((before+'\n').encode()).hexdigest(),
                            'patch': f'--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-{before}\n+{after}\n'})
        await call('apply_changeset', {'changes': changes})
        assert 'third' in (await call('read_text', {'path': 'a.txt'}))['content']
        assert 'after' in (await call('read_text', {'path': 'b.txt'}))['content']
        results.append({'test': 'frozen transactional two-file changeset', 'status': 'PASS'})
        mixed = [{'path': 'new-file.txt', 'operation': 'create', 'content': 'new\n', 'expected_sha256': None},
                 {'path': 'b.txt', 'operation': 'delete', 'expected_sha256': hashlib.sha256(b'after\n').hexdigest()}]
        await call('apply_changeset', {'changes': mixed})
        multi = await call('capability_invoke', {'capability_id': 'core.read_paths', 'arguments': {
            'paths': ['a.txt', 'new-file.txt', 'b.txt'], 'line_numbers': False}})
        assert not multi['is_error'], multi
        entries = multi['data']['results']
        assert entries[0]['content'] == 'third\n' and entries[1]['content'] == 'new\n' and entries[2]['status'] == 'error', entries
        results.append({'test': 'frozen multi-path read and create/delete changeset', 'status': 'PASS'})
        # Cross-capability composition must retain the child's exact receipt and
        # pass a previous result field through the normal mutation broker.
        await call('write_text', {'path': 'packaged-batch.txt', 'content': 'before\n'})
        import uuid
        receipt_id = uuid.uuid4().hex
        composition_id = uuid.uuid4().hex
        batch = await call('capability_invoke', {'capability_id': 'core.capability_batch', 'arguments': {'receipt_id': composition_id, 'steps': [
            {'id': 'read', 'capability_id': 'core.read_text', 'arguments': {'path': 'packaged-batch.txt'}, 'select': {}, 'parallel_group': 'reads'},
            {'id': 'other', 'capability_id': 'core.read_text', 'arguments': {'path': 'a.txt'}, 'select': {}, 'parallel_group': 'reads'},
            {'id': 'edit', 'capability_id': 'core.replace_text', 'arguments': {'path': 'packaged-batch.txt', 'old': 'before', 'new': 'after', 'receipt_id': receipt_id},
             'when_status': {'step': 'other', 'equals': 'completed'},
             'bindings': [{'argument': 'expected_sha256', 'from': {'step': 'read', 'path': ['data', 'sha256']}}], 'select': {}},
            {'id': 'verify', 'capability_id': 'core.read_text', 'arguments': {'path': 'packaged-batch.txt', 'line_numbers': False}, 'select': {'text': ['data', 'content']}}
        ]}})
        assert not batch['is_error'] and batch['data']['steps'][3]['result']['text'] == 'after\n', batch
        assert batch['data']['steps'][2]['handles']['execution_receipt']['task_id'] == receipt_id, batch
        assert batch['data']['composition_receipt_id'] == composition_id, batch
        assert not (await call('capability_invoke', {'capability_id': 'runtime.toolchain_inspect', 'arguments': {'programs': ['python', 'node']}}))['is_error']
        results.append({'test': 'frozen capability composition with child receipt and toolchain inspection', 'status': 'PASS'})
        if data is not None:
            fixture = data / 'workspace' / 'packaged-read-fixture'
            fixture.mkdir()
            utf16 = b'\xff\xfe' + 'one\r\n中文\r\n'.encode('utf-16-le')
            binary = b'\x00\xff\x11'
            (fixture / 'script.ps1').write_bytes(utf16)
            (fixture / 'artifact.bin').write_bytes(binary)
            glob = await call('capability_invoke', {'capability_id': 'core.read_paths', 'arguments': {
                'paths': [{'glob': 'packaged-read-fixture/**/*.ps1', 'start_line': 2}], 'line_numbers': False}})
            assert not glob['is_error'], glob
            entry = glob['data']['results'][0]
            assert entry['content'] == '中文\r\n' and entry['encoding'] == 'utf-16-le', entry
            assert entry['utf8_edit_compatible'] is False and entry['sha256'] == hashlib.sha256(utf16).hexdigest(), entry
            metadata = await call('capability_invoke', {'capability_id': 'core.read_paths', 'arguments': {
                'paths': [{'glob': 'packaged-read-fixture/*.bin'}], 'metadata_only': True}})
            entry = metadata['data']['results'][0]
            assert not metadata['is_error'] and entry['sha256'] == hashlib.sha256(binary).hexdigest(), metadata
            assert entry['size'] == 3 and 'content' not in entry, entry
            results.append({'test': 'frozen glob read, UTF-16 and binary SHA-256 metadata', 'status': 'PASS'})
            legacy = '中文\r\n'.encode('gb18030')
            (fixture / 'legacy.txt').write_bytes(legacy)
            await call('apply_changeset', {'changes': [
                {'path': 'packaged-read-fixture/script.ps1', 'expected_sha256': hashlib.sha256(utf16).hexdigest(),
                 'edits': [{'old': '中文', 'new': 'updated'}]},
                {'path': 'packaged-read-fixture/legacy.txt', 'expected_sha256': hashlib.sha256(legacy).hexdigest(),
                 'encoding': 'gb18030', 'edits': [{'old': '中文', 'new': 'changed'}]}]})
            assert (fixture/'script.ps1').read_bytes() == b'\xff\xfe' + 'one\r\nupdated\r\n'.encode('utf-16-le')
            assert (fixture/'legacy.txt').read_bytes() == 'changed\r\n'.encode('gb18030')
            import base64
            (fixture/'image.png').write_bytes(_png_fixture())
            media = await client.call_tool('capability_invoke', {'capability_id':'core.read_paths',
                'arguments': {'paths':['packaged-read-fixture/image.png'], 'media_mode':'content'}}, meta={"openai/session": "packaged-acceptance-fixture"})
            assert not media.is_error and [b.type for b in media.content] == ['text','resource_link','image'], media
            assert base64.b64decode(media.content[2].data) == _png_fixture()
            results.append({'test':'frozen mixed-encoding atomic edit and native image ResourceLink', 'status':'PASS'})
        if browser:
            import http.server
            import threading
            class Handler(http.server.BaseHTTPRequestHandler):
                def do_GET(self):
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/html; charset=utf-8')
                    self.end_headers()
                    self.wfile.write(b'<html><head><title>PLA packaged browser fixture</title></head><body><h1>PLA_BROWSER_PACKAGED_OK</h1></body></html>')
                def log_message(self, *args):
                    pass
            httpd = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                available = await call('capability_describe', {'capability_id': 'browser.inspect'})
                assert available['available'], available
                navigated = await call('capability_invoke', {'capability_id': 'browser.navigate',
                                       'arguments': {'url': f'http://127.0.0.1:{httpd.server_port}/'}})
                assert navigated['status'] == 'completed', navigated
                inspected = await call('capability_invoke', {'capability_id': 'browser.inspect', 'arguments': {}})
                assert 'PLA_BROWSER_PACKAGED_OK' in json.dumps(inspected), inspected
                results.append({'test': 'packaged browser Provider navigate and semantic inspection', 'status': 'PASS'})
            finally:
                httpd.shutdown()
                httpd.server_close()
        for name, args in [('read_text', {'path': '../config/desktop.json'}),
                           ('run_process', {'program': 'cmd.exe', 'args': ['/c', 'echo bypass']}),
                           ('write_text', {'root': 'pla', 'path': 'unauthorized-install-mutation.txt', 'content': 'must be refused'}),
                           ('read_text', {'root': 'pla', 'path': 'state/private.secret'})]:
            try:
                value = await client.call_tool('capability_invoke',
                    {'capability_id': native[name], 'arguments': args}, raise_on_error=False, meta={"openai/session": "packaged-acceptance-fixture"})
                assert value.is_error or value.data.get('is_error'), (name, 'unsafe call accepted')
            except Exception as exc:
                # Only tool errors establish rejection, not network/transport failures.
                from fastmcp.exceptions import ToolError
                if not isinstance(exc, ToolError):
                    raise
        results.append({'test': 'frozen traversal/program/private-path rejection', 'status': 'PASS'})
        if data:
            registry = await call('capability_invoke', {'capability_id': 'core.workspace_roots_get', 'arguments': {}})
            expected_sha = registry['data']['config_sha256']
            assert expected_sha
            value = await call('capability_invoke', {'capability_id': 'core.workspace_root_upsert',
                           'arguments': {'name': 'private', 'path': str(data), 'read': True, 'write': True,
                                         'execute': True, 'expected_sha256': expected_sha}, 'confirmation': 'INVOKE'})
            # P35 mutations use a durable failure receipt, not a transport error.
            assert value['status'] == 'failed' and value['is_error'] is True, value
            detail = value['data']
            assert detail['status'] == 'error' and detail['retry_safe'] is False, value
            assert detail['error']['type'] == 'ValueError' and 'private desktop data' in detail['error']['message'], value
            receipt = value['meta']['execution_receipt']
            task_id = detail['task_id']
            assert task_id and receipt['task_id'] == task_id and receipt['task_status'] == 'failed', receipt
            assert receipt['retry_safe'] is False, receipt
            task = await call('task_result', {'task_id': task_id})
            assert task['task_id'] == task_id and task['status'] == 'failed', task
            assert task['workspace_registry_recovery']['state'] == 'not_dispatched', task
            after = await call('capability_invoke', {'capability_id': 'core.workspace_roots_get', 'arguments': {}})
            assert after['data']['config_sha256'] == expected_sha, after
            assert 'private' not in {name.casefold() for name in after['data']['roots']}, after
            results.append({'test': 'frozen MCP workspace registration rejects private data even with confirmation', 'status': 'PASS'})
    return results


def _web_request(base, path, *, method="GET", token=None, origin=None,
                 body=None, extra_headers=None):
    headers = dict(extra_headers or {})
    if token:
        headers["Authorization"] = "Bearer " + token
    if origin:
        headers["Origin"] = origin
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    request = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=15) as response:
            return response.status, {str(key).casefold(): value for key, value in response.headers.items()}, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {str(key).casefold(): value for key, value in exc.headers.items()}, exc.read()


def _png_fixture():
    def chunk(kind, payload):
        return (struct.pack(">I", len(payload)) + kind + payload
                + struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\x00\x00\x00\xff"))
            + chunk(b"IEND", b""))


def exercise_web_api(port, token, origin, data):
    base = f"http://127.0.0.1:{port}/web/v1"
    results = []

    status, headers, raw = _web_request(base, "/tools", token=token, origin=origin)
    assert status == 200, (status, raw[:500])
    catalog = json.loads(raw)
    names = {row.get("name") for row in catalog.get("tools", [])}
    assert names == {"list_directory", "read_text", "run_process"}, names
    assert catalog.get("allowed_roots") == ["workspace"], catalog
    assert headers.get("access-control-allow-origin") == origin
    results.append({"test": "packaged Web API authenticated discovery and exact allow-list", "status": "PASS",
                    "tool_count": len(names), "root_count": len(catalog["allowed_roots"])})

    status, _, _ = _web_request(base, "/tools", origin=origin)
    assert status == 401, status
    status, _, _ = _web_request(base, "/tools", token=token, origin="http://127.0.0.1:8897")
    assert status == 403, status
    status, headers, _ = _web_request(
        base, "/tasks", method="OPTIONS", origin=origin,
        extra_headers={"Access-Control-Request-Method": "POST",
                       "Access-Control-Request-Headers": "Authorization, Content-Type"},
    )
    assert status == 200 and headers.get("access-control-allow-origin") == origin, (status, headers)
    results.append({"test": "packaged Web API rejects missing credentials and unapproved origins", "status": "PASS"})

    payload = {"tool": "run_process", "arguments": {
        "program": "python", "args": ["-c", "print('PLA_WEB_API_PACKAGED_OK')"],
        "root": "workspace",
    }}
    status, _, raw = _web_request(base, "/tasks", method="POST", token=token,
                                 origin=origin, body=payload)
    assert status == 202, (status, raw[:1000])
    task_id = json.loads(raw)["task_id"]
    deadline = time.monotonic() + 30
    task = None
    while time.monotonic() < deadline:
        status, _, raw = _web_request(base, "/tasks/" + task_id, token=token, origin=origin)
        assert status == 200, (status, raw[:1000])
        task = json.loads(raw)
        if task.get("status") in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.2)
    assert task and task.get("status") == "completed", task
    assert "PLA_WEB_API_PACKAGED_OK" in json.dumps(task.get("result")), task
    results.append({"test": "packaged Web API submits and tracks a real local process task", "status": "PASS"})

    workspace = data / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    image = _png_fixture()
    (workspace / "packaged-web-api.png").write_bytes(image)
    status, headers, received = _web_request(
        base, "/artifact?root=workspace&path=packaged-web-api.png",
        token=token, origin=origin,
    )
    assert status == 200 and headers.get("content-type") == "image/png" and received == image
    results.append({"test": "packaged Web API returns a bounded PNG artifact", "status": "PASS",
                    "artifact_bytes": len(received)})
    return results


async def exercise_http_restart(port):
    endpoint = f'http://127.0.0.1:{port}/mcp'
    async with Client(endpoint, timeout=15) as client:
        queued = await client.call_tool('capability_invoke', {
            'capability_id': 'runtime.restart_http',
            'arguments': {},
            'confirmation': 'INVOKE',
        }, meta={"openai/session": "packaged-acceptance-fixture"})
        assert not queued.is_error and not queued.data['is_error'], queued
        request_id = queued.data['data']['request_id']

    deadline = time.monotonic() + 45
    last_connect_error = None
    while time.monotonic() < deadline:
        await asyncio.sleep(0.25)
        try:
            async with Client(endpoint, timeout=8) as client:
                response = await client.call_tool('capability_invoke', {
                    'capability_id': 'runtime.restart_status',
                    'arguments': {'request_id': request_id},
                }, meta={"openai/session": "packaged-acceptance-fixture"})
        except Exception as exc:
            last_connect_error = type(exc).__name__
            continue

        assert not response.is_error and not response.data['is_error'], response
        status = response.data['data']
        if status.get('state') == 'completed':
            result = status.get('result') or {}
            old_pid, new_pid = result.get('old_pid'), result.get('new_pid')
            assert old_pid and new_pid and old_pid != new_pid, status
            return {
                'test': 'frozen HTTP restart through Desktop Lifecycle Supervisor',
                'status': 'PASS',
                'old_pid': old_pid,
                'new_pid': new_pid,
            }
        if status.get('state') == 'failed':
            raise AssertionError(f'Frozen HTTP restart failed: {status}')

    raise AssertionError(
        f'Frozen HTTP restart did not complete within 45 seconds; last reconnect error: {last_connect_error}'
    )


async def exercise_reviewed_shell(port, rpc, authorized):
    """Only the isolated fixture's private management channel approves harmless test commands."""
    async with Client(f'http://127.0.0.1:{port}/mcp', timeout=15) as client:
        async def invoke(name, args, allow_error=False):
            value = await client.call_tool('capability_invoke', {'capability_id': name, 'arguments': args}, meta={"openai/session": "packaged-acceptance-fixture"})
            if (value.is_error or value.data.get('is_error')) and not allow_error:
                raise AssertionError(value)
            return value.data['data']
        capabilities = await invoke('runtime.capability_catalog', {'provider_id': 'runtime'})
        ids = {item['id'] for item in capabilities['capabilities']}
        assert {'runtime.process_shell_request', 'runtime.process_shell_status', 'runtime.shell_catalog'} <= ids
        cmd = "Write-Output 'PLA_PACKAGED_REVIEWED_SHELL_OK' | ForEach-Object { $_ }"
        submitted = await invoke('runtime.process_shell_request', {'cmd': cmd})
        assert submitted['status'] == 'awaiting_local_review', submitted
        request_id = submitted['request_id']
        pending = rpc('reviewed_shell', {'operation': 'list'})['pending']
        proposal = next(item for item in pending if item['request_id'] == request_id)
        assert proposal['proposal']['cmd'] == cmd
        assert (await invoke('runtime.process_shell_status', {'request_id': request_id}))['status'] == 'awaiting_local_review'
        # Test-only decision on the dedicated temporary manager started below.
        rpc('reviewed_shell', {'operation': 'decide', 'request_id': request_id,
                               'expected_sha256': proposal['proposal_sha256'], 'approve': True})
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            observed = await invoke('runtime.process_shell_status', {'request_id': request_id})
            if observed['status'] not in {'decision_pending', 'running'}:
                break
            await asyncio.sleep(0.2)
        assert observed['status'] == 'completed', observed
        assert 'PLA_PACKAGED_REVIEWED_SHELL_OK' in observed['result']['stdout'], observed
        interpreter_catalog = await invoke('runtime.shell_catalog', {})
        installed = {item['id']: item for item in interpreter_catalog['shells'] if item.get('available')}
        cases = {
            'powershell': (
                "$env:PLA_SHELL_TEST='VALUE'\n'alpha','beta' | ForEach-Object { $_.ToUpperInvariant() } | Set-Content -LiteralPath 'oneshot-pipeline.txt'\nGet-Content -LiteralPath 'oneshot-pipeline.txt'\nWrite-Output $env:PLA_SHELL_TEST\n[Console]::WriteLine('PLA_ONESHOT_STDOUT_POWERSHELL_OK')\n[Console]::Error.WriteLine('PLA_ONESHOT_STDERR_POWERSHELL_OK')\nexit 7",
                'PLA_ONESHOT_STDOUT_POWERSHELL_OK', 'PLA_ONESHOT_STDERR_POWERSHELL_OK'),
            'pwsh': (
                "$env:PLA_SHELL_TEST='VALUE'\n'alpha','beta' | ForEach-Object { $_.ToUpperInvariant() } | Set-Content -LiteralPath 'oneshot-pipeline.txt'\nGet-Content -LiteralPath 'oneshot-pipeline.txt'\nWrite-Output $env:PLA_SHELL_TEST\n[Console]::WriteLine('PLA_ONESHOT_STDOUT_PWSH_OK')\n[Console]::Error.WriteLine('PLA_ONESHOT_STDERR_PWSH_OK')\nexit 7",
                'PLA_ONESHOT_STDOUT_PWSH_OK', 'PLA_ONESHOT_STDERR_PWSH_OK'),
            'cmd': (
                '@echo off\r\nset PLA_SHELL_TEST=VALUE\r\n(echo alpha&echo beta) | findstr /i "a" > oneshot-pipeline.txt\r\ntype oneshot-pipeline.txt\r\necho %PLA_SHELL_TEST%\r\necho PLA_ONESHOT_STDOUT_CMD_OK\r\necho PLA_ONESHOT_STDERR_CMD_OK 1>&2\r\nexit /b 7\r\n',
                'PLA_ONESHOT_STDOUT_CMD_OK', 'PLA_ONESHOT_STDERR_CMD_OK'),
            'git-bash': (
                "export PLA_SHELL_TEST=VALUE\nprintf 'alpha\\nbeta\\n' | tr '[:lower:]' '[:upper:]' > oneshot-pipeline.txt\ncat oneshot-pipeline.txt\nprintf '%s\\n' \"$PLA_SHELL_TEST\"\nprintf 'PLA_ONESHOT_STDOUT_GIT_BASH_OK\\n'\nprintf 'PLA_ONESHOT_STDERR_GIT_BASH_OK\\n' >&2\nexit 7\n",
                'PLA_ONESHOT_STDOUT_GIT_BASH_OK', 'PLA_ONESHOT_STDERR_GIT_BASH_OK'),
            'wsl': (
                "export PLA_SHELL_TEST=VALUE\nprintf 'alpha\\nbeta\\n' | tr '[:lower:]' '[:upper:]' > oneshot-pipeline.txt\ncat oneshot-pipeline.txt\nprintf '%s\\n' \"$PLA_SHELL_TEST\"\nprintf 'PLA_ONESHOT_STDOUT_WSL_OK\\n'\nprintf 'PLA_ONESHOT_STDERR_WSL_OK\\n' >&2\nexit 7\n",
                'PLA_ONESHOT_STDOUT_WSL_OK', 'PLA_ONESHOT_STDERR_WSL_OK'),
        }

        async def submit_and_approve(shell_id, script, cwd, timeout=30, monitor_image=None):
            args = {'cmd': script, 'shell': shell_id, 'root': 'approved', 'cwd': cwd, 'timeout': timeout}
            if shell_id == 'wsl':
                args['distribution'] = (installed[shell_id].get('distributions') or [None])[0]
            submitted = await invoke('runtime.process_shell_request', args)
            assert submitted['status'] == 'awaiting_local_review', submitted
            before = _windows_process_ids(monitor_image) if monitor_image else set()
            monitored_pids = set()
            pending = rpc('reviewed_shell', {'operation': 'list'})['pending']
            item = next(entry for entry in pending if entry['request_id'] == submitted['request_id'])
            rpc('reviewed_shell', {'operation': 'decide', 'request_id': submitted['request_id'],
                                   'expected_sha256': item['proposal_sha256'], 'approve': True})
            deadline = time.monotonic() + max(30, timeout + 15)
            observed_shell = None
            while time.monotonic() < deadline:
                observed_shell = await invoke('runtime.process_shell_status', {'request_id': submitted['request_id']}, allow_error=True)
                if monitor_image:
                    monitored_pids.update(_windows_process_ids(monitor_image) - before)
                if observed_shell['status'] not in {'awaiting_local_review', 'decision_pending', 'approved', 'starting', 'running'}:
                    break
                await asyncio.sleep(.1)
            assert observed_shell is not None, submitted
            return submitted, observed_shell, monitored_pids

        comprehensive = []
        for shell_id in ('powershell', 'pwsh', 'cmd', 'git-bash', 'wsl'):
            if shell_id not in installed:
                continue
            cwd_dir = authorized / ('reviewed-shell-' + shell_id)
            cwd_dir.mkdir(parents=True, exist_ok=True)
            submitted, observed_shell, _ = await submit_and_approve(shell_id, cases[shell_id][0], cwd_dir.name)
            stdout_marker, stderr_marker = cases[shell_id][1:]
            result = observed_shell.get('result') or {}
            assert observed_shell['status'] == 'failed' and result.get('returncode') == 7, observed_shell
            assert stdout_marker in result.get('stdout', '') and stderr_marker in result.get('stderr', ''), observed_shell
            assert result.get('cleanup_verified') is True and result.get('output_capture', {}).get('status') == 'complete', observed_shell
            pipeline = cwd_dir / 'oneshot-pipeline.txt'
            assert pipeline.is_file(), {'shell': shell_id, 'cwd': str(cwd_dir)}
            raw = pipeline.read_bytes()
            content = raw.decode('utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8', errors='replace')
            expected_pipeline = ('alpha', 'beta') if shell_id == 'cmd' else ('ALPHA', 'BETA')
            assert all(token in content for token in expected_pipeline) and 'VALUE' in result.get('stdout', ''), {
                'shell': shell_id, 'pipeline': content, 'stdout': result.get('stdout')}

            timeout_script = {
                'powershell': "Start-Process -FilePath $env:ComSpec -ArgumentList '/c','ping -t 127.0.0.1 >nul' -PassThru | Out-Null; Start-Sleep -Seconds 12",
                'pwsh': "Start-Process -FilePath $env:ComSpec -ArgumentList '/c','ping -t 127.0.0.1 >nul' -PassThru | Out-Null; Start-Sleep -Seconds 12",
                'cmd': '@echo off\r\nstart "" /b cmd.exe /c "ping -t 127.0.0.1 >nul"\r\nping -n 8 127.0.0.1 >nul\r\n',
                'git-bash': 'sleep 120 &\nsleep 12\n',
                'wsl': 'sleep 120 &\nsleep 12\n',
            }[shell_id]
            timeout_image = {'powershell': 'ping.exe', 'pwsh': 'ping.exe', 'cmd': 'ping.exe',
                             'git-bash': 'sleep.exe', 'wsl': None}[shell_id]
            timed, timeout_result, timeout_children = await submit_and_approve(
                shell_id, timeout_script, cwd_dir.name, timeout=5, monitor_image=timeout_image)
            assert timeout_result['status'] == 'timeout', timeout_result
            assert (timeout_result.get('result') or {}).get('cleanup_verified') is True, timeout_result
            if timeout_image:
                assert timeout_children, {'shell': shell_id, 'timeout': timeout_result, 'message': 'timeout fixture did not start an observable child'}
                assert _wait_for_processes_gone(timeout_image, timeout_children), {
                    'shell': shell_id, 'image': timeout_image, 'pids': sorted(timeout_children)}
            comprehensive.append({'shell': shell_id, 'nonzero_exit': 7, 'stdout_stderr': 'separate', 'timeout': 'PASS', 'status': 'PASS'})
        # Isolated fixture only: verify a locally granted standing rule never
        # retroactively approves old proposals, and revocation stops new launches.
        original = await invoke('runtime.process_shell_request', {'cmd': cmd})
        pending = rpc('reviewed_shell', {'operation': 'list'})['pending']
        original_record = next(item for item in pending if item['request_id'] == original['request_id'])
        rules = rpc('reviewed_shell', {'operation': 'rules'})
        rules = rpc('reviewed_shell', {'operation': 'grant_exact', 'request_id': original['request_id'],
                      'expected_sha256': original_record['proposal_sha256'], 'config_sha256': rules['config_sha256']})
        await asyncio.sleep(.05)
        repeated = await invoke('runtime.process_shell_request', {'cmd': cmd})
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            result = await invoke('runtime.process_shell_status', {'request_id': repeated['request_id']})
            if result['status'] not in {'awaiting_local_review', 'running'}:
                break
            await asyncio.sleep(.2)
        assert result['status'] == 'completed' and result['authorization'] == 'exact_rule', result
        assert 'PLA_PACKAGED_REVIEWED_SHELL_OK' in result['result']['stdout'], result
        assert (await invoke('runtime.process_shell_status', {'request_id': original['request_id']}))['status'] == 'awaiting_local_review'
        rpc('reviewed_shell', {'operation': 'revoke_exact', 'rule_id': original_record['proposal_sha256'],
                               'config_sha256': rules['config_sha256']})
        after = await invoke('runtime.process_shell_request', {'cmd': cmd})
        await asyncio.sleep(1.5)
        assert (await invoke('runtime.process_shell_status', {'request_id': after['request_id']}))['status'] == 'awaiting_local_review'
    return {'test': 'frozen reviewed Shell one-shot pipelines, redirection, environment, cwd, stdout/stderr, nonzero exit, timeout and exact-rule revocation', 'status': 'PASS', 'shells_exercised': comprehensive}


async def exercise_host_shell_session(port, rpc, authorized):
    """Verify every installed Host Shell through the real packaged MCP/Manager path."""
    async with Client(f'http://127.0.0.1:{port}/mcp', timeout=15) as client:
        meta = {"openai/session": "packaged-host-shell-fixture"}

        async def invoke(name, args, allow_error=False):
            value = await client.call_tool('capability_invoke', {
                'capability_id': name, 'arguments': args
            }, meta=meta)
            if (value.is_error or value.data.get('is_error')) and not allow_error:
                raise AssertionError(value)
            return value.data['data']

        catalog = await invoke('runtime.capability_catalog', {'provider_id': 'runtime'})
        ids = {item['id'] for item in catalog['capabilities']}
        assert {'runtime.shell_catalog', 'runtime.host_shell_session_request',
                'runtime.host_shell_session_status', 'runtime.process_shell_request',
                'runtime.process_shell_status', 'runtime.process_session'} <= ids
        assert 'runtime.host_shell_session_approve' not in ids
        discovered = await invoke('runtime.shell_catalog', {})
        available = {item['id']: item for item in discovered['shells'] if item.get('available')}
        commands = {
            'powershell': ("Write-Output 'PLA_PACKAGED_POWERSHELL_OK'", 'PLA_PACKAGED_POWERSHELL_OK'),
            'pwsh': ("Write-Output 'PLA_PACKAGED_PWSH_OK'", 'PLA_PACKAGED_PWSH_OK'),
            'cmd': ('echo PLA_PACKAGED_CMD_OK', 'PLA_PACKAGED_CMD_OK'),
            'git-bash': ("printf 'PLA_PACKAGED_GIT_BASH_OK\\n'", 'PLA_PACKAGED_GIT_BASH_OK'),
            'wsl': ("printf 'PLA_PACKAGED_WSL_OK\\n'", 'PLA_PACKAGED_WSL_OK'),
        }
        composite = {
            'powershell': ["$env:PLA_SHELL_TEST='VALUE'", "'alpha','beta' | ForEach-Object { $_.ToUpperInvariant() } | Set-Content -LiteralPath 'pipeline.txt'", "Get-Content -LiteralPath 'pipeline.txt'", "Write-Output $env:PLA_SHELL_TEST", "Write-Output 'PLA_INTERACTIVE_STDOUT_POWERSHELL_OK'", "[Console]::Error.WriteLine('PLA_INTERACTIVE_STDERR_POWERSHELL_OK')"],
            'pwsh': ["$env:PLA_SHELL_TEST='VALUE'", "'alpha','beta' | ForEach-Object { $_.ToUpperInvariant() } | Set-Content -LiteralPath 'pipeline.txt'", "Get-Content -LiteralPath 'pipeline.txt'", "Write-Output $env:PLA_SHELL_TEST", "Write-Output 'PLA_INTERACTIVE_STDOUT_PWSH_OK'", "[Console]::Error.WriteLine('PLA_INTERACTIVE_STDERR_PWSH_OK')"],
            'cmd': ['set PLA_SHELL_TEST=VALUE', '(echo alpha&echo beta) | findstr /i "a" > pipeline.txt', 'type pipeline.txt', 'echo %PLA_SHELL_TEST%', 'echo PLA_INTERACTIVE_STDOUT_CMD_OK', 'echo PLA_INTERACTIVE_STDERR_CMD_OK 1>&2'],
            'git-bash': ['export PLA_SHELL_TEST=VALUE', "printf 'alpha\\nbeta\\n' | tr '[:lower:]' '[:upper:]' > pipeline.txt", 'cat pipeline.txt', 'printf "%s\\n" "$PLA_SHELL_TEST"', "printf 'PLA_INTERACTIVE_STDOUT_GIT_BASH_OK\\n'", "printf 'PLA_INTERACTIVE_STDERR_GIT_BASH_OK\\n' >&2"],
            'wsl': ['export PLA_SHELL_TEST=VALUE', "printf 'alpha\\nbeta\\n' | tr '[:lower:]' '[:upper:]' > pipeline.txt", 'cat pipeline.txt', 'printf "%s\\n" "$PLA_SHELL_TEST"', "printf 'PLA_INTERACTIVE_STDOUT_WSL_OK\\n'", "printf 'PLA_INTERACTIVE_STDERR_WSL_OK\\n' >&2"],
        }
        stdout_markers = {
            'powershell': 'PLA_INTERACTIVE_STDOUT_POWERSHELL_OK', 'pwsh': 'PLA_INTERACTIVE_STDOUT_PWSH_OK',
            'cmd': 'PLA_INTERACTIVE_STDOUT_CMD_OK', 'git-bash': 'PLA_INTERACTIVE_STDOUT_GIT_BASH_OK',
            'wsl': 'PLA_INTERACTIVE_STDOUT_WSL_OK',
        }
        stderr_markers = {
            'powershell': 'PLA_INTERACTIVE_STDERR_POWERSHELL_OK', 'pwsh': 'PLA_INTERACTIVE_STDERR_PWSH_OK',
            'cmd': 'PLA_INTERACTIVE_STDERR_CMD_OK', 'git-bash': 'PLA_INTERACTIVE_STDERR_GIT_BASH_OK',
            'wsl': 'PLA_INTERACTIVE_STDERR_WSL_OK',
        }
        page_commands = {
            # Do not place the complete end marker in the typed command: ConPTY
            # echoes input, so the reader could otherwise mistake the echo for
            # command output and stop before the Shell has executed it.
            'powershell': "Write-Output ('X' * 20000); Write-Output ([string]::Concat('PLA_PAGE','_END'))",
            'pwsh': "Write-Output ('X' * 20000); Write-Output ([string]::Concat('PLA_PAGE','_END'))",
            'cmd': '@for /L %i in (1,1,2000) do @<nul set /p \"=1234567890\"\r\nset \"PLA_PAGE=PLA_PAGE\"\r\necho %PLA_PAGE%_END',
            'git-bash': r"head -c 20000 /dev/zero | tr '\000' 'X'; printf '%s%s\n' 'PLA_PAGE' '_END'",
            'wsl': r"head -c 20000 /dev/zero | tr '\000' 'X'; printf '%s%s\n' 'PLA_PAGE' '_END'",
        }
        page_tokens = {
            'powershell': {'X': 20000},
            'pwsh': {'X': 20000},
            'cmd': {'1234567890': 2000},
            'git-bash': {'X': 20000},
            'wsl': {'X': 20000},
        }
        page_minimums = {'powershell': 2, 'pwsh': 2, 'cmd': 2, 'git-bash': 2, 'wsl': 2}
        exercised = []
        audit_checked = []
        child_processes_checked = []

        async def approve_request(shell, distribution=None, cwd='.'):
            args = {'shell': shell, 'root': 'approved', 'cwd': cwd}
            if distribution:
                args['distribution'] = distribution
            proposal = await invoke('runtime.host_shell_session_request', args)
            assert proposal['status'] == 'awaiting_local_review', proposal
            pending = rpc('host_shell_session', {'operation': 'list'})['pending']
            item = next(entry for entry in pending if entry['request_id'] == proposal['request_id'])
            decision = rpc('host_shell_session', {
                'operation': 'decide', 'request_id': proposal['request_id'],
                'expected_sha256': item['proposal_sha256'], 'approve': True,
            })
            assert decision['status'] == 'approved', decision
            deadline = time.monotonic() + 15
            observed = None
            while time.monotonic() < deadline:
                observed = await invoke('runtime.host_shell_session_status', {'request_id': proposal['request_id']})
                if observed['status'] not in {'starting', 'approved'}:
                    break
                await asyncio.sleep(.1)
            assert observed and observed['status'] == 'running' and observed.get('session_id'), observed
            return proposal, observed

        async def confirm_child_session_closed(proposal, observed):
            session_id = observed['session_id']
            closed = await invoke('runtime.process_session', {
                'action': 'close', 'session_id': session_id,
            })
            assert (closed['status'] == 'closed'
                    and closed.get('cleanup_verified') is True
                    and closed.get('audit_complete') is True), closed
            # Session close and the admission receipt are separate state domains.
            # The next request may be accepted only once the Runtime has verified
            # and durably committed the preceding terminal receipt. Poll the
            # original request; never retry a new launch or bypass the gate.
            deadline = time.monotonic() + 10
            final = None
            while time.monotonic() < deadline:
                final = await invoke('runtime.host_shell_session_status', {
                    'request_id': proposal['request_id'],
                })
                assert final['status'] not in {'uncertain', 'failed'}, final
                if final['status'] in {'closed', 'exited'}:
                    break
                await asyncio.sleep(.1)
            assert (final and final['status'] in {'closed', 'exited'}
                    and final.get('session_id') == session_id
                    and (final.get('result') or {}).get('cleanup_verified') is True
                    and final.get('audit_complete') is True), final
            listing = rpc('host_shell_session', {'operation': 'list'})
            assert not any(item['request_id'] == proposal['request_id']
                           for item in listing['active']), listing
            receipt = next((item for item in listing['recent']
                            if item['request_id'] == proposal['request_id']), None)
            assert (receipt and receipt.get('session_id') == session_id
                    and receipt.get('cleanup_verified') is True
                    and receipt.get('audit_events_truncated') is not True
                    and any(event.get('event') == 'runtime_terminal'
                            for event in receipt.get('audit_events', []))), receipt

        for shell in ('powershell', 'pwsh', 'cmd', 'git-bash', 'wsl'):
            if shell not in available:
                continue
            distribution = (available[shell].get('distributions') or [None])[0] if shell == 'wsl' else None
            cwd_dir = authorized / ('host-shell-' + shell)
            cwd_dir.mkdir(parents=True, exist_ok=True)
            proposal, observed = await approve_request(shell, distribution, cwd_dir.name)
            session_id = observed['session_id']
            resized = await invoke('runtime.process_session', {
                'action': 'resize', 'session_id': session_id, 'columns': 100, 'rows': 32,
            })
            assert resized['columns'] == 100 and resized['rows'] == 32, resized
            for command in composite[shell]:
                await invoke('runtime.process_session', {
                    'action': 'write', 'session_id': session_id, 'input': command + '\r',
                })
            cursor, seen = 0, ''
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline and (stdout_markers[shell] not in seen or stderr_markers[shell] not in seen):
                page = await invoke('runtime.process_session', {
                    'action': 'read', 'session_id': session_id, 'cursor': cursor,
                    'wait_seconds': .25, 'max_output_bytes': 20_000,
                })
                cursor = page['next_cursor']
                seen += ''.join(event.get('data', {}).get('content', '')
                                for event in page.get('events', []) if event.get('type') == 'output')
            assert stdout_markers[shell] in seen and stderr_markers[shell] in seen, {'shell': shell, 'output': seen}
            assert 'VALUE' in seen, {'shell': shell, 'output': seen}
            pipeline = cwd_dir / 'pipeline.txt'
            assert pipeline.is_file(), {'shell': shell, 'cwd': str(cwd_dir)}
            raw = pipeline.read_bytes()
            pipeline_text = raw.decode('utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8', errors='replace')
            expected_pipeline = ('alpha', 'beta') if shell == 'cmd' else ('ALPHA', 'BETA')
            assert all(token in pipeline_text for token in expected_pipeline), {'shell': shell, 'pipeline': pipeline_text}

            # Force cursor-addressed paging across several complete output events.
            # A marker can arrive just before the shell paints its next prompt.
            # Drain until the ConPTY output is quiet so the next command is not
            # typed while the preceding command is still returning to its prompt.
            quiet_deadline = time.monotonic() + 6
            quiet_since = time.monotonic()
            while time.monotonic() < quiet_deadline:
                quiet_page = await invoke('runtime.process_session', {
                    'action': 'read', 'session_id': session_id, 'cursor': cursor,
                    'wait_seconds': .25, 'max_output_bytes': 20_000,
                })
                quiet_events = quiet_page.get('events', [])
                cursor = quiet_page['next_cursor']
                if quiet_events:
                    seen += ''.join(event.get('data', {}).get('content', '')
                                    for event in quiet_events if event.get('type') == 'output')
                    quiet_since = time.monotonic()
                elif time.monotonic() - quiet_since >= .5:
                    break
            await invoke('runtime.process_session', {
                'action': 'write', 'session_id': session_id, 'input': page_commands[shell] + '\r',
            })
            page_cursor, page_output, page_count = cursor, '', 0
            last_page = None
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and 'PLA_PAGE_END' not in page_output:
                output_page = await invoke('runtime.process_session', {
                    'action': 'read', 'session_id': session_id, 'cursor': page_cursor,
                    'wait_seconds': .25, 'max_output_bytes': 16_384, 'complete_events': True,
                })
                last_page = output_page
                page_cursor = output_page['next_cursor']
                page_count += 1
                if output_page.get('output_omitted_bytes', 0):
                    raise AssertionError({'shell': shell, 'output_page_truncated': output_page})
                page_output += ''.join(event.get('data', {}).get('content', '')
                                       for event in output_page.get('events', []) if event.get('type') == 'output')
            token_counts = {token: page_output.count(token) for token in page_tokens[shell]}
            assert 'PLA_PAGE_END' in page_output and all(
                token_counts[token] >= minimum for token, minimum in page_tokens[shell].items()
            ) and page_count >= page_minimums[shell], {
                'shell': shell, 'pages': page_count, 'token_counts': token_counts,
                'tail': page_output[-300:], 'cursor': page_cursor,
                'last_page': ({key: last_page.get(key) for key in (
                    'status', 'returncode', 'has_more', 'events_truncated', 'dropped_through_cursor',
                    'output_original_bytes', 'output_returned_bytes', 'output_omitted_bytes',
                )} if last_page else None),
                'last_page_event_count': len(last_page.get('events', [])) if last_page else None}

            # A different ChatGPT conversation cannot inspect or write this session.
            async with Client(f'http://127.0.0.1:{port}/mcp', timeout=15) as other:
                other_meta = {"openai/session": "packaged-host-shell-other-fixture"}
                for capability, arguments in (
                    ('runtime.host_shell_session_status', {'request_id': proposal['request_id']}),
                    ('runtime.process_session', {'action': 'read', 'session_id': session_id, 'cursor': 0}),
                ):
                    denied = await other.call_tool('capability_invoke', {
                        'capability_id': capability, 'arguments': arguments,
                    }, raise_on_error=False, meta=other_meta)
                    assert denied.is_error or denied.data.get('is_error') is True, {
                        'capability': capability, 'result': denied}

            exit_commands = {
                'powershell': 'exit 0', 'pwsh': 'exit 0', 'cmd': 'exit 0',
                'git-bash': 'exit 0', 'wsl': 'exit 0',
            }
            await invoke('runtime.process_session', {
                'action': 'write', 'session_id': session_id, 'input': exit_commands[shell] + '\r',
            })
            deadline = time.monotonic() + 10
            final = None
            while time.monotonic() < deadline:
                final = await invoke('runtime.host_shell_session_status', {'request_id': proposal['request_id']}, allow_error=True)
                final_returncode = (final.get('result') or {}).get('returncode')
                if final.get('status') in {'exited', 'closed', 'failed'} and final_returncode is not None:
                    break
                await asyncio.sleep(.1)
            assert final and (final.get('result') or {}).get('returncode') == 0, {'shell': shell, 'status': final}
            assert (final.get('result') or {}).get('cleanup_verified') is True and final.get('audit_complete') is True, {
                'shell': shell, 'status': final}
            closed = await invoke('runtime.process_session', {'action': 'close', 'session_id': session_id})
            assert closed['status'] == 'closed', closed
            deadline = time.monotonic() + 5
            terminal = None
            while time.monotonic() < deadline:
                terminal = await invoke('runtime.host_shell_session_status', {'request_id': proposal['request_id']})
                if terminal['status'] in {'closed', 'exited', 'failed'}:
                    break
                await asyncio.sleep(.1)
            recent = rpc('host_shell_session', {'operation': 'list'})['recent']
            receipt = next(item for item in recent if item['request_id'] == proposal['request_id'])
            event_names = {item.get('event') for item in receipt.get('audit_events', [])}
            assert {'request_created', 'desktop_approved', 'runtime_launch_claimed',
                    'runtime_session_started', 'runtime_session_attached', 'session_interaction',
                    'session_output_read', 'process_exit', 'process_tree_cleanup', 'runtime_terminal'} <= event_names, {
                'shell': shell, 'events': sorted(event_names)}
            assert receipt.get('cleanup_verified') is True and receipt.get('audit_events_truncated') is not True, receipt
            exercised.append(shell)
            audit_checked.append(shell)

        assert 'powershell' in exercised and 'cmd' in exercised, exercised

        # Verify real child processes are reaped from the same Windows Job
        # Object for every installed Windows interpreter.
        child_cases = {
            'powershell': ('ping.exe', "$p = Start-Process -FilePath $env:ComSpec -ArgumentList '/c','ping -t 127.0.0.1 >nul' -PassThru; Write-Output ('PLA_CHILD_PID=' + $p.Id)"),
            'pwsh': ('ping.exe', "$p = Start-Process -FilePath $env:ComSpec -ArgumentList '/c','ping -t 127.0.0.1 >nul' -PassThru; Write-Output ('PLA_CHILD_PID=' + $p.Id)"),
            'cmd': ('ping.exe', 'start "" /b cmd.exe /c "ping -t 127.0.0.1 >nul" & echo PLA_CHILD_STARTED'),
            'git-bash': ('sleep.exe', 'sleep 120 & echo PLA_CHILD_STARTED=$!'),
        }
        for shell, (image_name, child_command) in child_cases.items():
            if shell not in available:
                continue
            before = _windows_process_ids(image_name)
            cwd_dir = authorized / ('host-shell-child-' + shell)
            cwd_dir.mkdir(parents=True, exist_ok=True)
            proposal, observed = await approve_request(shell, None, cwd_dir.name)
            await invoke('runtime.process_session', {
                'action': 'write', 'session_id': observed['session_id'], 'input': child_command + '\r',
            })
            child_pids = _wait_for_new_processes(image_name, before)
            terminated = await invoke('runtime.process_session', {
                'action': 'terminate', 'session_id': observed['session_id'],
            })
            assert terminated.get('cleanup_verified') is True, {'shell': shell, 'result': terminated}
            assert _wait_for_processes_gone(image_name, child_pids), {
                'shell': shell, 'image': image_name, 'pids': sorted(child_pids)}
            await confirm_child_session_closed(proposal, observed)
            child_processes_checked.append(shell)

        if 'wsl' in available:
            distribution = (available['wsl'].get('distributions') or [None])[0]
            cwd_dir = authorized / 'host-shell-child-wsl'
            cwd_dir.mkdir(parents=True, exist_ok=True)
            proposal, observed = await approve_request('wsl', distribution, cwd_dir.name)
            await invoke('runtime.process_session', {
                'action': 'write', 'session_id': observed['session_id'],
                'input': 'sleep 120 & echo PLA_WSL_CHILD_STARTED=$!\r',
            })
            cursor, output = 0, ''
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and 'PLA_WSL_CHILD_STARTED=' not in output:
                page = await invoke('runtime.process_session', {
                    'action': 'read', 'session_id': observed['session_id'], 'cursor': cursor,
                    'wait_seconds': .25, 'max_output_bytes': 20_000,
                })
                cursor = page['next_cursor']
                output += ''.join(event.get('data', {}).get('content', '')
                                  for event in page.get('events', []) if event.get('type') == 'output')
            assert 'PLA_WSL_CHILD_STARTED=' in output, output
            terminated = await invoke('runtime.process_session', {
                'action': 'terminate', 'session_id': observed['session_id'],
            })
            assert terminated.get('cleanup_verified') is True, terminated
            await confirm_child_session_closed(proposal, observed)
            child_processes_checked.append('wsl-linux-process-group')

        # Verify the private Desktop force-termination path independently of MCP close.
        if 'cmd' in available:
            before = _windows_process_ids('ping.exe')
            proposal, observed = await approve_request('cmd')
            await invoke('runtime.process_session', {
                'action': 'write', 'session_id': observed['session_id'],
                'input': 'start "" /b cmd.exe /c "ping -t 127.0.0.1 >nul" & echo PLA_DESKTOP_CHILD_STARTED\r',
            })
            child_pids = _wait_for_new_processes('ping.exe', before)
            termination = rpc('host_shell_session', {'operation': 'terminate', 'request_id': proposal['request_id']})
            assert termination['status'] == 'termination_requested', termination
            deadline = time.monotonic() + 12
            final = None
            while time.monotonic() < deadline:
                final = await invoke('runtime.host_shell_session_status', {'request_id': proposal['request_id']}, allow_error=True)
                if final['status'] in {'closed', 'uncertain'}:
                    break
                await asyncio.sleep(.1)
            assert (final and final['status'] == 'closed'
                    and (final.get('result') or {}).get('cleanup_verified') is True
                    and final.get('audit_complete') is True), final
            assert _wait_for_processes_gone('ping.exe', child_pids), sorted(child_pids)
            child_processes_checked.append('desktop-force-termination-cmd')

        return {'test': 'frozen shared Shell registry; interactive composite commands, output paging, conversation isolation, Windows Job Object child cleanup, WSL process-group cleanup and Desktop force-termination',
                'status': 'PASS', 'shells_exercised': exercised,
                'audit_checked': audit_checked,
                'child_processes_checked': child_processes_checked,
                'desktop_force_termination': 'PASS' if 'cmd' in available else 'NOT AVAILABLE',
                'unavailable_shells': {key: value.get('diagnostic') for key, value in {
                    item['id']: item for item in discovered['shells'] if not item.get('available')
                }.items()}}


async def exercise_shell_authorization_modes(port, rpc, authorized):
    """Exercise the private Desktop policy switch and both packaged Shell paths."""
    async with Client(f'http://127.0.0.1:{port}/mcp', timeout=20) as client:
        meta = {"openai/session": "packaged-shell-authorization-fixture"}

        async def invoke(capability, arguments):
            value = await client.call_tool('capability_invoke', {
                'capability_id': capability, 'arguments': arguments,
            }, meta=meta)
            assert not value.is_error and not value.data.get('is_error'), value
            return value.data['data']

        catalog = await invoke('runtime.capability_catalog', {'provider_id': 'runtime'})
        ids = {item['id'] for item in catalog['capabilities']}
        assert {'runtime.process_shell_request', 'runtime.process_shell_status',
                'runtime.host_shell_session_request', 'runtime.host_shell_session_status',
                'runtime.process_session'} <= ids
        assert not any('shell_authorization' in item or 'host_shell_session_approve' in item for item in ids), ids

        initial = rpc('host_shell_authorization', {'operation': 'get'})
        assert initial['mode'] == initial['effective_mode'] == 'reviewed', initial

        # A request created under Reviewed must remain pending after switching
        # modes. A new trust grant never retroactively authorizes old proposals.
        old = await invoke('runtime.process_shell_request', {
            'cmd': "Write-Output ('PLA_OLD_' + 'REVIEWED_REQUEST')", 'root': 'approved',
        })
        assert old['authorization_mode_at_request'] == 'reviewed', old
        trusted = rpc('host_shell_authorization', {
            'operation': 'set', 'mode': 'trusted', 'duration_seconds': 900,
            'expected_sha256': initial['config_sha256'],
        })
        assert trusted['mode'] == trusted['effective_mode'] == 'trusted', trusted
        assert 'approved' in trusted['allowed_roots'] and trusted['remaining_seconds'] > 0, trusted
        await asyncio.sleep(1.5)
        old_status = await invoke('runtime.process_shell_status', {'request_id': old['request_id']})
        assert old_status['status'] == 'awaiting_local_review', old_status
        old_pending = rpc('reviewed_shell', {'operation': 'list'})['pending']
        old_record = next(item for item in old_pending if item['request_id'] == old['request_id'])
        rpc('reviewed_shell', {'operation': 'decide', 'request_id': old['request_id'],
                               'expected_sha256': old_record['proposal_sha256'], 'approve': False})

        async def auto_one_shot(mode):
            marker = f'PLA_AUTO_{mode.upper()}_ONESHOT_OK'
            command = f"Write-Output ('PLA_AUTO_' + '{mode.upper()}' + '_ONESHOT_OK')"
            submitted = await invoke('runtime.process_shell_request', {
                'cmd': command, 'shell': 'powershell', 'root': 'approved', 'cwd': '.', 'timeout': 30,
            })
            assert submitted['authorization_mode_at_request'] == mode, submitted
            assert submitted['status'] == 'awaiting_local_review', submitted
            deadline = time.monotonic() + 20
            observed = None
            while time.monotonic() < deadline:
                observed = await invoke('runtime.process_shell_status', {'request_id': submitted['request_id']})
                if observed['status'] not in {'awaiting_local_review', 'decision_pending', 'running'}:
                    break
                await asyncio.sleep(.2)
            assert observed and observed['status'] == 'completed', observed
            assert observed.get('authorization') == f'desktop_{mode}_policy', observed
            assert observed.get('authorization_mode_at_request') == mode, observed
            assert marker in (observed.get('result') or {}).get('stdout', ''), observed
            assert (observed.get('result') or {}).get('cleanup_verified') is True, observed
            events = {item.get('event') for item in observed.get('audit_events', [])}
            assert f'desktop_{mode}_policy_authorized' in events, sorted(events)
            return submitted['request_id']

        async def auto_interactive(mode):
            marker = f'PLA_AUTO_{mode.upper()}_INTERACTIVE_OK'
            proposal = await invoke('runtime.host_shell_session_request', {
                'shell': 'powershell', 'root': 'approved', 'cwd': '.',
            })
            assert proposal['status'] == 'awaiting_local_review', proposal
            assert proposal['authorization_mode_at_request'] == mode, proposal
            deadline = time.monotonic() + 20
            observed = None
            while time.monotonic() < deadline:
                observed = await invoke('runtime.host_shell_session_status', {'request_id': proposal['request_id']})
                if observed['status'] not in {'awaiting_local_review', 'decision_pending', 'starting'}:
                    break
                await asyncio.sleep(.1)
            assert observed and observed['status'] == 'running' and observed.get('session_id'), observed
            source = f'desktop_{mode}_policy'
            assert observed.get('approval_source') == source, observed
            events = {item.get('event') for item in observed.get('audit_events', [])}
            assert f'{source}_authorized' in events, sorted(events)
            session_id = observed['session_id']
            await invoke('runtime.process_session', {
                'action': 'write', 'session_id': session_id,
                'input': f"Write-Output ('PLA_AUTO_' + '{mode.upper()}' + '_INTERACTIVE_OK')\r",
            })
            cursor, output = 0, ''
            deadline = time.monotonic() + 12
            while time.monotonic() < deadline and marker not in output:
                page = await invoke('runtime.process_session', {
                    'action': 'read', 'session_id': session_id, 'cursor': cursor,
                    'wait_seconds': .25, 'max_output_bytes': 20_000,
                })
                cursor = page['next_cursor']
                output += ''.join(event.get('data', {}).get('content', '')
                                  for event in page.get('events', []) if event.get('type') == 'output')
            assert marker in output, {'request_id': proposal['request_id'], 'output': output[-1000:]}
            await invoke('runtime.process_session', {
                'action': 'write', 'session_id': session_id, 'input': 'exit 0\r',
            })
            deadline = time.monotonic() + 12
            final = None
            while time.monotonic() < deadline:
                final = await invoke('runtime.host_shell_session_status', {'request_id': proposal['request_id']})
                if final['status'] in {'exited', 'closed', 'failed', 'uncertain'}:
                    break
                await asyncio.sleep(.1)
            assert final and final['status'] in {'exited', 'closed'} and final.get('returncode') == 0, final
            assert final.get('cleanup_verified') is True and final.get('audit_complete') is True, final
            closed = await invoke('runtime.process_session', {'action': 'close', 'session_id': session_id})
            assert closed['status'] == 'closed', closed
            return proposal['request_id']

        trusted_one_shot = await auto_one_shot('trusted')
        trusted_interactive = await auto_interactive('trusted')

        current = rpc('host_shell_authorization', {'operation': 'get'})
        unrestricted = rpc('host_shell_authorization', {
            'operation': 'set', 'mode': 'unrestricted', 'confirm_unrestricted': True,
            'expected_sha256': current['config_sha256'],
        })
        assert unrestricted['mode'] == unrestricted['effective_mode'] == 'unrestricted', unrestricted
        assert unrestricted['expires_at'] is None and unrestricted['allowed_roots'] == [], unrestricted
        unrestricted_one_shot = await auto_one_shot('unrestricted')
        unrestricted_interactive = await auto_interactive('unrestricted')

        current = rpc('host_shell_authorization', {'operation': 'get'})
        reviewed = rpc('host_shell_authorization', {
            'operation': 'set', 'mode': 'reviewed', 'expected_sha256': current['config_sha256'],
        })
        assert reviewed['mode'] == reviewed['effective_mode'] == 'reviewed', reviewed
        assert reviewed.get('revoked_active_work', {}).get('complete') is True, reviewed
        after_revoke = await invoke('runtime.process_shell_request', {
            'cmd': "Write-Output ('PLA_REVIEWED_' + 'REQUIRES_APPROVAL')",
            'shell': 'powershell', 'root': 'approved', 'cwd': '.',
        })
        await asyncio.sleep(1.5)
        after_revoke_status = await invoke('runtime.process_shell_status', {'request_id': after_revoke['request_id']})
        assert after_revoke_status['status'] == 'awaiting_local_review', after_revoke_status
        pending = rpc('reviewed_shell', {'operation': 'list'})['pending']
        pending_record = next(item for item in pending if item['request_id'] == after_revoke['request_id'])
        rpc('reviewed_shell', {'operation': 'decide', 'request_id': after_revoke['request_id'],
                               'expected_sha256': pending_record['proposal_sha256'], 'approve': False})

        return {
            'test': 'packaged Reviewed/Trusted/Unrestricted Desktop Shell authorization across one-shot and interactive execution',
            'status': 'PASS',
            'trusted': {'one_shot': trusted_one_shot, 'interactive': trusted_interactive},
            'unrestricted': {'one_shot': unrestricted_one_shot, 'interactive': unrestricted_interactive},
            'reviewed_restored': True,
            'old_reviewed_request_not_retroactively_authorized': True,
        }


async def exercise_sandbox(port, rpc, authorized):
    """Frozen Runner + real non-elevated AppContainer and local test-only policy."""
    fixture = authorized / 'sandbox-input.txt'
    canary = authorized / 'sandbox-canary.txt'
    fixture.write_text('fixture-17', encoding='utf-8')
    canary.write_text('do-not-change', encoding='utf-8')
    async with Client(f'http://127.0.0.1:{port}/mcp', timeout=20) as client:
        async def invoke(cap, args):
            value = await client.call_tool('capability_invoke', {'capability_id': cap, 'arguments': args}, meta={"openai/session": "packaged-acceptance-fixture"})
            assert not value.is_error and not value.data['is_error'], value
            return value.data['data']
        policy = rpc('reviewed_shell', {'operation': 'sandbox_policy'})
        assert not policy['enabled'], policy
        refused = await client.call_tool('capability_invoke', {'capability_id': 'runtime.sandbox_submit', 'arguments': {'cmd': "Write-Output 'disabled'"}}, raise_on_error=False, meta={"openai/session": "packaged-acceptance-fixture"})
        assert refused.is_error or refused.data['is_error'], refused
        policy = rpc('reviewed_shell', {'operation': 'sandbox_set_enabled', 'enabled': True,
                                      'expected_sha256': policy['config_sha256']})
        try:
            quote = str(canary).replace("'", "''")
            async def job(engine, cmd):
                submitted = await invoke('runtime.sandbox_submit', {'engine': engine, 'cmd': cmd, 'root': 'approved',
                    'inputs': ['sandbox-input.txt'], 'outputs': ['sandbox-output.txt'], 'timeout': 30})
                assert submitted['status'] == 'accepted', submitted
                deadline = time.monotonic() + 45
                while time.monotonic() < deadline:
                    result = await invoke('runtime.sandbox_status', {'execution_request_id': submitted['execution_request_id']})
                    if result['status'] != 'running':
                        break
                    await asyncio.sleep(.2)
                assert result['status'] == 'completed' and result['sandbox_mode'] == 'windows_appcontainer', result
                assert result['token_verified'] and not result['host_fallback'] and result['process_tree'] == 'job_confirmed_empty', result
                assert result['outputs'][0]['content'].strip() == 'fixture-17', result
                assert not (authorized / 'sandbox-output.txt').exists(), result
                return result
            outcome = await job('powershell', "Get-Content sandbox-input.txt | Set-Content -Encoding UTF8 sandbox-output.txt; "
                f"try {{ [IO.File]::WriteAllText('{quote}', 'BAD'); Write-Output 'BAD' }} catch {{ Write-Output 'HOST-DENIED' }}")
            assert 'HOST-DENIED' in outcome['stdout']['content'], outcome
            assert canary.read_text(encoding='utf-8') == 'do-not-change'
            await job('python', "from pathlib import Path; Path('sandbox-output.txt').write_text(Path('sandbox-input.txt').read_text())")
            pending = await invoke('runtime.sandbox_submit', {'cmd': 'Start-Sleep -Seconds 20', 'timeout': 30})
            assert pending['status'] == 'accepted', pending
            cancelled = await invoke('runtime.sandbox_cancel', {'execution_request_id': pending['execution_request_id']})
            assert cancelled['status'] == 'cancellation_requested', cancelled
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                value = await client.call_tool('capability_invoke', {'capability_id': 'runtime.sandbox_status',
                    'arguments': {'execution_request_id': pending['execution_request_id']}}, raise_on_error=False, meta={"openai/session": "packaged-acceptance-fixture"})
                assert not value.is_error and isinstance(value.data, dict), value
                result = value.data['data']
                assert not value.data['is_error'] or result['status'] == 'cancelled', value
                if result['status'] != 'running':
                    break
                await asyncio.sleep(.2)
            assert result['status'] == 'cancelled', result
        finally:
            rpc('reviewed_shell', {'operation': 'sandbox_set_enabled', 'enabled': False,
                                    'expected_sha256': policy['config_sha256']})
    return {'test': 'frozen AppContainer Runner, PowerShell/Python staged input/output, host write denied, local authorization', 'status': 'PASS'}


async def exercise_project_sandbox(port, rpc, authorized):
    """Frozen routed project execution and explicit transactional publication."""
    import hashlib
    fixture = authorized / 'sandbox-project-fixture'
    fixture.mkdir()
    (fixture / 'source.txt').write_text('original', encoding='utf-8')
    (fixture / 'package.json').write_text('{"name":"pla-fixture","version":"1.0.0","scripts":{"build":"node build.js"}}', encoding='utf-8')
    (fixture / 'node_modules/localdep').mkdir(parents=True)
    (fixture / 'node_modules/localdep/index.js').write_text("module.exports='node-ok';", encoding='utf-8')
    (fixture / 'build.js').write_text("require('fs').writeFileSync('node.out', require('localdep'))", encoding='utf-8')
    async with Client(f'http://127.0.0.1:{port}/mcp', timeout=20) as client:
        async def invoke(suffix, args):
            value = await client.call_tool('capability_invoke', {'capability_id': 'runtime.sandbox_project_' + suffix,
                                                                'arguments': args}, raise_on_error=False, meta={"openai/session": "packaged-acceptance-fixture"})
            assert not value.is_error and not value.data['is_error'], value
            return value.data['data']

        async def job(suffix, args):
            submitted = await invoke(suffix, args)
            assert submitted['status'] == 'accepted', submitted
            deadline = time.monotonic() + max(100, args.get('timeout', 0) + 180)
            while time.monotonic() < deadline:
                result = await invoke('poll', {'execution_request_id': submitted['execution_request_id']})
                if result['status'] != 'running':
                    assert result['status'] == 'completed' and not result.get('host_fallback'), result
                    return result
                await asyncio.sleep(.3)
            raise AssertionError('Frozen project execution timed out')

        policy = rpc('reviewed_shell', {'operation': 'sandbox_policy'})
        assert not policy['enabled'], policy
        policy = rpc('reviewed_shell', {'operation': 'sandbox_set_enabled', 'enabled': True,
                                      'expected_sha256': policy['config_sha256']})
        sdk_results = []
        try:
            opened = await job('open', {'root':'approved', 'cwd':fixture.name})
            project_id = opened['project_id']
            assert opened['event_id'], opened
            run = await job('run', {'project_id':project_id, 'toolchains':['python','node','git'], 'timeout':75,
                'cmd':"git init --quiet; if ($LASTEXITCODE) {exit $LASTEXITCODE}; "
                      "git add source.txt; if ($LASTEXITCODE) {exit $LASTEXITCODE}; "
                      "git -c user.name=PLA -c user.email=pla@example.invalid commit -qm fixture; if ($LASTEXITCODE) {exit $LASTEXITCODE}; "
                      "Set-Content -Encoding UTF8 source.txt 'changed'; git diff -- source.txt; if ($LASTEXITCODE) {exit $LASTEXITCODE}; Write-Output 'GIT_DONE'; "
                      "python -c \"from pathlib import Path; Path('artifact.bin').write_bytes(bytes([0,255,17]))\"; "
                      "if ($LASTEXITCODE) {exit $LASTEXITCODE}; Write-Output 'PYTHON_DONE'; "
                      "Write-Output ('NODE_PATH_LENGTHS:' + $env:PLA_SANDBOX_NODE_EXE.Length + ',' + $env:PLA_SANDBOX_NPM_CLI.Length + ',' + (Get-Location).ProviderPath.Length); "
                      "if ($env:NODE_DISABLE_COMPILE_CACHE -ne '1') {throw 'Sandbox Node compile cache was not disabled'}; "
                      "Write-Output 'NPM_START'; npm run build --offline; if ($LASTEXITCODE) {exit $LASTEXITCODE}; Write-Output 'NPM_DONE'; "
                      "npx --version; $code=$LASTEXITCODE; if ($code -eq 0) {Write-Output 'NPX_DONE'}; exit $code"})
            assert run['token_verified'] and run['snapshot_promoted'] and run['process_tree'] == 'job_confirmed_empty', run
            assert run['generation'] != opened['generation'], run
            output = run['stdout']['content'].splitlines()
            assert all(marker in output for marker in ('GIT_DONE', 'PYTHON_DONE', 'NPM_START', 'NPM_DONE', 'NPX_DONE')), run
            path_lengths = [line.partition(':')[2] for line in output if line.startswith('NODE_PATH_LENGTHS:')]
            assert len(path_lengths) == 1, run
            node_exe_chars, npm_cli_chars, cwd_chars = map(int, path_lengths[0].split(','))
            assert min(node_exe_chars, npm_cli_chars, cwd_chars) > 0, run
            # A separate observation call resumes polling the same live job.
            live = await invoke('run', {'project_id':project_id, 'interactive':True, 'timeout':45,
                'cmd':"python -u -c \"print('READY', flush=True); print('INPUT:'+input(), flush=True)\"; exit $LASTEXITCODE"})
            request_id = live['execution_request_id']
            cursor = 0
            observed = ''
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                value = await invoke('poll', {'execution_request_id':request_id, 'stdout_cursor':cursor})
                stream = value['incremental_output']['stdout']
                cursor = stream['cursor']
                observed += stream['content']
                if 'READY' in observed:
                    assert value['status'] == 'running', value
                    break
                await asyncio.sleep(.2)
            assert 'READY' in observed, observed
            await invoke('input', {'execution_request_id':request_id, 'text':'fixture-answer\n'})
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                value = await invoke('poll', {'execution_request_id':request_id, 'stdout_cursor':cursor})
                stream = value['incremental_output']['stdout']
                cursor = stream['cursor']
                observed += stream['content']
                if value['status'] != 'running':
                    break
                await asyncio.sleep(.2)
            assert value['status'] == 'completed' and 'INPUT:fixture-answer' in observed, value
            assert (fixture / 'source.txt').read_text(encoding='utf-8') == 'original'
            assert not (fixture / 'artifact.bin').exists()
            assert not (fixture / '.git').exists()
            status = await invoke('status', {'project_id':project_id})
            assert status['change_count'] == 3 and status['generation'] == value['generation'], status
            published = await job('publish', {'project_id':project_id, 'generation':status['generation'],
                                               'paths':['source.txt','artifact.bin','node.out']})
            assert published['receipt']['status'] == 'destination_verified', published
            assert published['event_id'], published
            assert (fixture / 'artifact.bin').read_bytes() == bytes([0,255,17])
            assert (fixture / 'node.out').read_text() == 'node-ok'
            assert (fixture / 'source.txt').read_text(encoding='utf-8-sig').strip() == 'changed'
            binary = next(change for change in published['receipt']['changes'] if change['path'] == 'artifact.bin')
            assert binary['after']['sha256'] == hashlib.sha256(bytes([0,255,17])).hexdigest(), binary
            assert (await invoke('status', {'project_id':project_id}))['change_count'] == 0
            cmd = await job('run', {'project_id':project_id, 'shell':'cmd', 'toolchains':[], 'cmd':'echo CMD-FROZEN-OK\r\nexit /b 0'})
            assert cmd['token_verified'] and cmd['retained_terminal_output'], cmd
            assert 'CMD-FROZEN-OK' in cmd['incremental_output']['stdout']['content'], cmd
            assert (await invoke('close', {'project_id':project_id}))['closed']
            # Operator-provisioned SDKs are optional; when explicitly selected
            # in the build environment, fail the gate if actual frozen SDK
            # builds or verified publication fail. Never fetch dependencies.
            sdk_cases = {
                'java': ({'Main.java': 'class Main { public static void main(String[] a){System.out.println("JAVA-FROZEN");} }'},
                         "javac Main.java; if ($LASTEXITCODE) {exit $LASTEXITCODE}; java Main; exit $LASTEXITCODE",
                         'Main.class', 'JAVA-FROZEN'),
                'go': ({'go.mod': 'module example.invalid/fixture\n\ngo 1.22\n',
                        'main.go': 'package main\nimport "fmt"\nfunc main(){fmt.Println("GO-FROZEN")}\n'},
                       "go build -p 2 -o artifact.exe .; if ($LASTEXITCODE) {exit $LASTEXITCODE}; & .\\artifact.exe; exit $LASTEXITCODE",
                       'artifact.exe', 'GO-FROZEN'),
                'dotnet': ({'Fixture.csproj': '<Project Sdk="Microsoft.NET.Sdk"><PropertyGroup><OutputType>Exe</OutputType><TargetFramework>net8.0</TargetFramework><UseAppHost>false</UseAppHost><NuGetAudit>false</NuGetAudit></PropertyGroup></Project>',
                            'Program.cs': 'System.Console.WriteLine("DOTNET-FROZEN");'},
                           "dotnet restore Fixture.csproj --configfile $env:PLA_SANDBOX_NUGET_CONFIG --disable-parallel; if ($LASTEXITCODE) {exit $LASTEXITCODE}; dotnet build Fixture.csproj --no-restore -m:1 -p:UseSharedCompilation=false; if ($LASTEXITCODE) {exit $LASTEXITCODE}; dotnet bin/Debug/net8.0/Fixture.dll; exit $LASTEXITCODE",
                           'bin/Debug/net8.0/Fixture.dll', 'DOTNET-FROZEN'),
                'rust': ({'Cargo.toml': '[package]\nname="fixture"\nversion="0.1.0"\nedition="2021"\n',
                          'src/main.rs': 'fn main(){println!("RUST-FROZEN");}'},
                         "cargo build --offline -j1; if ($LASTEXITCODE) {exit $LASTEXITCODE}; Copy-Item -LiteralPath (Join-Path $env:CARGO_TARGET_DIR 'debug/fixture.exe') artifact.exe; & .\\artifact.exe; exit $LASTEXITCODE",
                         'artifact.exe', 'RUST-FROZEN'),
            }
            for sdk, (files, script, artifact, marker) in sdk_cases.items():
                if not os.environ.get('PLA_SANDBOX_' + sdk.upper() + '_HOME'):
                    continue
                sdk_fixture = authorized / ('sandbox-sdk-' + sdk)
                sdk_fixture.mkdir()
                for name, content in files.items():
                    path = sdk_fixture / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(content, encoding='utf-8')
                opened = await job('open', {'root':'approved','cwd':sdk_fixture.name})
                sdk_project = opened['project_id']
                executed = await job('run', {'project_id':sdk_project,'toolchains':[sdk],'cmd':script,'timeout':180})
                assert executed['token_verified'] and executed['process_tree'] == 'job_confirmed_empty', executed
                assert marker in executed['incremental_output']['stdout']['content'], executed
                assert not (sdk_fixture/artifact).exists()
                status = await invoke('status', {'project_id':sdk_project})
                delivered = await job('publish', {'project_id':sdk_project,'generation':status['generation'],'paths':[artifact]})
                assert delivered['receipt']['status'] == 'destination_verified', delivered
                actual = hashlib.sha256((sdk_fixture/artifact).read_bytes()).hexdigest()
                assert delivered['receipt']['changes'][0]['after']['sha256'] == actual
                assert (await invoke('close', {'project_id':sdk_project}))['closed']
                sdk_results.append({'sdk':sdk, 'artifact_sha256':actual, 'status':'PASS'})
        finally:
            rpc('reviewed_shell', {'operation': 'sandbox_set_enabled', 'enabled': False,
                                    'expected_sha256': policy['config_sha256']})
    return {'test': 'frozen project snapshot, PowerShell/CMD/Python/Git/npm, interactive polling and verified binary publication', 'status': 'PASS',
            'explicitly_provisioned_sdk_results': sdk_results,
            'node_project_diagnostics': {'node_exe_path_chars': node_exe_chars,
                                         'npm_cli_path_chars': npm_cli_chars, 'cwd_path_chars': cwd_chars,
                                         'compile_cache_disabled': True, 'command_timeout_seconds': 75}}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--resources', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--browser', action='store_true')
    args = parser.parse_args()
    resources = args.resources.resolve()
    data = Path(tempfile.mkdtemp(prefix='pla-desktop-packaged-'))
    authorized = Path(tempfile.mkdtemp(prefix='pla-approved-workspace-'))
    # Match the Windows path spelling produced by Tauri's resource_dir().
    # Ordinary absolute paths missed a production-only Electron launch failure.
    manager_resources = str(resources)
    if os.name == 'nt' and not manager_resources.startswith('\\\\?\\'):
        manager_resources = ('\\\\?\\UNC\\' + manager_resources[2:]
                             if manager_resources.startswith('\\\\') else '\\\\?\\' + manager_resources)
    command = [str(resources / 'runtime/pla-runtime.exe'), 'manager', '--data-dir', str(data),
               '--resources', manager_resources]
    bundled_mode = (resources / 'mode-engine').exists()
    if bundled_mode:
        command.append('--isolated-mode-engine')
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, encoding='utf-8')
    def rpc(command, fields=None):
        process.stdin.write(json.dumps({'command': command, 'args': fields or {}})+'\n')
        process.stdin.flush()
        raw = process.stdout.readline()
        if not raw:
            raise RuntimeError(process.stderr.read())
        result = json.loads(raw)
        assert result['ok'], result
        return result['result']
    report = {'payload': str(resources), 'isolated_data': str(data), 'authorized_workspace': str(authorized),
              'isolated_data_path_chars': len(str(data)), 'authorized_workspace_path_chars': len(str(authorized)), 'tests': [],
              'desktop_human_approval_ui': 'NOT TESTED; packaged fixture calls the private Desktop Manager decision entrypoint',
              'tunnel_e2e': 'NOT TESTED', 'chatgpt_e2e': 'NOT TESTED', 'clean_windows': 'NOT TESTED'}
    try:
        rpc('status')
        rpc('workspace_save', {'name': 'approved', 'path': str(authorized), 'read': True, 'write': True, 'execute': True, 'expected_sha256': None})
        # An ephemeral port selected only for this isolated test.
        import socket
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            browser_port = listener.getsockname()[1]
        origin = 'http://127.0.0.1:8896'
        rpc('configure', {
            'runtime_port': port, 'browser_port': browser_port, 'browser_enabled': args.browser,
            'web_api_enabled': True, 'web_api_allowed_origins': [origin],
            'web_api_allowed_tools': ['list_directory', 'read_text', 'run_process'],
            'web_api_allowed_roots': ['workspace'],
        })
        started = rpc('start')
        assert started['runtime'] == 'ready'
        if bundled_mode:
            mode = started['mode_engine']
            assert mode['state'] == 'ready' and 0 < mode['port'] < 65536 and mode['port'] != 48765, mode
            report['tests'].append({'test': 'frozen bundled mode engine starts on isolated port', 'status': 'PASS'})
        lifecycle_status_path = data / 'state' / 'lifecycle' / 'broker_status.json'
        broker_status = json.loads(lifecycle_status_path.read_text(encoding='utf-8'))
        assert broker_status.get('state') == 'running', broker_status
        assert broker_status.get('pid') == process.pid, broker_status
        report['tests'].append({'test': 'frozen Desktop Manager starts the packaged Lifecycle Supervisor', 'status': 'PASS'})
        assert rpc('verify')['local_mcp'] == 'PASS'
        credentials = rpc('web_api_token')
        assert credentials['endpoint'] == f'http://127.0.0.1:{port}/web/v1'
        probe = rpc('web_api_test')
        assert probe['ok'] and probe['tool_count'] == 3 and probe['root_count'] == 1, probe
        report['tests'] += asyncio.run(exercise(port, args.browser, data))
        report['tests'].append(asyncio.run(exercise_ownership(port)))
        from office_policy_mcp import exercise_office_policy
        report['tests'].append(asyncio.run(exercise_office_policy(resources)))
        report['tests'].append(asyncio.run(exercise_reviewed_shell(port, rpc, authorized)))
        report['tests'].append(asyncio.run(exercise_host_shell_session(port, rpc, authorized)))
        report['tests'].append(asyncio.run(exercise_shell_authorization_modes(port, rpc, authorized)))
        report['tests'].append(asyncio.run(exercise_sandbox(port, rpc, authorized)))
        report['tests'].append(asyncio.run(exercise_project_sandbox(port, rpc, authorized)))
        report['tests'] += exercise_web_api(port, credentials['token'], origin, data)
        # Exercise the actual frozen importer, not the host's pypdf module.
        from pypdf import PdfWriter
        writer = PdfWriter()
        writer.add_blank_page(width=72, height=72)
        writer.add_blank_page(width=72, height=72)
        with (authorized / 'sample.pdf').open('wb') as handle:
            writer.write(handle)
        async def read_pdf():
            async with Client(f'http://127.0.0.1:{port}/mcp', timeout=15) as client:
                result = await client.call_tool('capability_invoke', {
                    'capability_id': 'core.extract_document_text',
                    'arguments': {'root': 'approved', 'path': 'sample.pdf', 'start': 2, 'end': 2}}, meta={"openai/session": "packaged-acceptance-fixture"})
                assert not result.is_error and not result.data['is_error'], result
                value = result.data['data']
                assert value['format'] == 'pdf' and value['unit_count'] == 2, result
                assert value['content'].startswith('[Page 2]'), result
        asyncio.run(read_pdf())
        report['tests'].append({'test': 'frozen PDF text extraction with bundled pypdf', 'status': 'PASS'})
        first_token = credentials['token']
        rpc('stop')
        if bundled_mode:
            mode = rpc('status')['mode_engine']
            assert mode['state'] == 'stopped', mode
            report['tests'].append({'test': 'frozen bundled mode engine stops with Desktop Manager', 'status': 'PASS'})
        broker_status = json.loads(lifecycle_status_path.read_text(encoding='utf-8'))
        assert broker_status.get('state') == 'stopped', broker_status
        report['tests'].append({'test': 'frozen Lifecycle Supervisor shuts down cleanly with Desktop Manager', 'status': 'PASS'})
        restarted = rpc('start')
        assert restarted['runtime'] == 'ready'
        if bundled_mode:
            mode = restarted['mode_engine']
            assert mode['state'] == 'ready' and 0 < mode['port'] < 65536 and mode['port'] != 48765, mode
            report['tests'].append({'test': 'frozen bundled mode engine restarts on isolated port', 'status': 'PASS'})
        renewed = rpc('web_api_token')
        assert renewed['token'] != first_token, 'Web API token did not rotate on Runtime restart'
        assert rpc('web_api_test')['ok']
        report['tests'].append({'test': 'frozen stop/restart, persistent configuration and Web API token rotation', 'status': 'PASS'})
        restart_result = asyncio.run(exercise_http_restart(port))
        manager_status = rpc('status')
        assert manager_status['runtime'] == 'ready', manager_status
        assert manager_status['owned_processes']['runtime']['pid'] == restart_result['new_pid'], manager_status
        report['tests'].append(restart_result)
        rpc('stop')
        broker_status = json.loads(lifecycle_status_path.read_text(encoding='utf-8'))
        assert broker_status.get('state') == 'stopped', broker_status
    except Exception as exc:
        report['tests'].append({'test': 'packaged MCP acceptance', 'status': 'FAIL', 'error': str(exc)})
        raise
    finally:
        process.stdin.close()
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
        print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
