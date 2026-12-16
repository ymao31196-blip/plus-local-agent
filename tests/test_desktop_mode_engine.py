"""Opt-in Manager ownership of the source-built mode engine."""
from types import SimpleNamespace
from unittest.mock import Mock
import hashlib
import json

import pytest

from desktop_runtime.manager import Manager


def test_mode_engine_disabled_by_default(tmp_path):
    manager = Manager(tmp_path / 'data', tmp_path / 'resources')
    assert manager.mode_engine is None
    assert manager._mode_engine_status() == {'state': 'disabled'}
    manager._start_mode_engine_if_selected()
    manager._stop_mode_engine()


def test_mode_engine_uses_explicitly_packaged_resource(tmp_path):
    resource=tmp_path/'resources/mode-engine'
    resource.mkdir(parents=True)
    manager=Manager(tmp_path/'data',tmp_path/'resources')
    assert manager.mode_engine.artifact==resource
    assert manager.mode_engine.require_portable
    assert manager.mode_engine.port == 48765
    with pytest.raises(FileNotFoundError): manager.mode_engine._verify()


def test_packaged_acceptance_mode_engine_uses_separate_port(tmp_path):
    resource = tmp_path / 'resources' / 'mode-engine'
    resource.mkdir(parents=True)
    manager = Manager(tmp_path / 'data', tmp_path / 'resources', isolated_mode_engine=True)
    assert manager.mode_engine.require_portable
    assert manager.mode_engine.port == 0


@pytest.mark.parametrize(('value', 'expected'), [
    (r'\\?\D:\PLA Desktop\resources\mode-engine\app', r'D:\PLA Desktop\resources\mode-engine\app'),
    (r'\\?\UNC\server\share\app', r'\\server\share\app'),
    (r'D:\PLA Desktop\resources\mode-engine\app', r'D:\PLA Desktop\resources\mode-engine\app'),
    (r'\\?\Volume{fixture}\app', r'\\?\Volume{fixture}\app'),
    ('/tmp/engine/app', '/tmp/engine/app'),
])
def test_electron_boundary_normalizes_only_verbatim_filesystem_paths(value, expected):
    from desktop_runtime.mode_engine import _electron_path
    assert _electron_path(value) == expected


def test_portable_engine_integrity_inventory(tmp_path):
    from desktop_runtime.mode_engine import ModeEngineProcess
    resource=tmp_path/'engine'
    files={'app/main.cjs':b'// fixture', 'app/node_modules/dependency/index.js':b'// fixture', 'runtime/electron.exe':b'fixture only'}
    for name,data in files.items():
        target=resource/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
    hashes={name:hashlib.sha256(data).hexdigest() for name,data in files.items()}
    metadata={'upstream_commit':'ebbf2ba70da9ff79e6e98af772acf7556b36f907','requires_installed_cos':False,'portable':True,'plan':True,
              'app_sha256':{'main.cjs':hashes['app/main.cjs']},'electron':'runtime/electron.exe','locked_dependencies':'app/node_modules','packaged_files_sha256':hashes}
    (resource/'PLA_COS_BACKEND_STAGE.json').write_text(json.dumps(metadata),encoding='utf-8')
    engine=ModeEngineProcess(resource,tmp_path/'data',require_portable=True)
    assert engine._verify()[1]==resource/'runtime/electron.exe'
    (resource/'app/extra.js').write_text('unexpected',encoding='utf-8')
    with pytest.raises(ValueError,match='inventory'): engine._verify()
    (resource/'app/extra.js').unlink()
    (resource/'runtime/electron.exe').write_bytes(b'tampered')
    with pytest.raises(ValueError,match='verification'): engine._verify()


def test_mode_engine_follows_owned_runtime_and_reports_only_status(tmp_path, monkeypatch):
    manager = Manager(tmp_path / 'data', tmp_path / 'resources',
                      mode_engine_artifact=tmp_path / 'artifact')
    engine = manager.mode_engine
    assert engine.data == tmp_path / 'data' / 'mode-engine'
    assert engine.port == 48765
    assert manager._mode_engine_status() == {'state': 'stopped'}

    def start():
        engine.child = SimpleNamespace(poll=lambda: None)
        engine.ready = {'port': 48765, 'secureStorage': True}

    def stop():
        engine.child = None
        engine.ready = None
        return True

    monkeypatch.setattr(engine, 'start', Mock(side_effect=start))
    monkeypatch.setattr(engine, 'stop', Mock(side_effect=stop))
    monkeypatch.setattr(manager, '_alive', lambda role: role == 'runtime')
    monkeypatch.setattr(manager._lifecycle_supervisor, 'start', Mock())
    monkeypatch.setattr(manager, 'status', manager._mode_engine_status)
    assert manager.start() == {'state': 'ready', 'port': 48765}
    assert manager.start() == {'state': 'ready', 'port': 48765}
    engine.start.assert_called_once()
    manager.stop()
    engine.stop.assert_called_once()
    assert manager._mode_engine_status() == {'state': 'stopped'}


def test_mode_engine_failure_does_not_fail_mcp_runtime(tmp_path, monkeypatch):
    manager = Manager(tmp_path / 'data', tmp_path / 'resources',
                      mode_engine_artifact=tmp_path / 'artifact')
    monkeypatch.setattr(manager.mode_engine, 'start', Mock(side_effect=RuntimeError('private diagnostic')))
    monkeypatch.setattr(manager, '_alive', lambda role: role == 'runtime')
    monkeypatch.setattr(manager._lifecycle_supervisor, 'start', Mock())
    monkeypatch.setattr(manager, 'status', manager._mode_engine_status)
    assert manager.start() == {'state': 'failed', 'error': 'RuntimeError'}
    assert 'private diagnostic' not in '\n'.join(manager.logs)
    manager._lifecycle_supervisor.start.assert_called_once()
    manager.stop()
