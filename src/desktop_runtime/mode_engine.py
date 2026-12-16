"""Private owner of the pinned PLA mode-engine child (development stage).

The child owns the original CoS bridge and stores; this supervisor does not
make mode decisions, start a tunnel, or invoke local tools. No global process
discovery or termination is used. Only the process we started is controlled.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time


def _electron_path(path) -> str:
    """Translate resolved Win32 filesystem paths at the Electron boundary.

    Tauri supplies verbatim paths to the Manager on Windows. Python can
    verify those paths directly, but Electron treats a verbatim app path
    as an invalid application entry point. Keep the same canonical location
    while converting drive/UNC spelling for child argv, cwd and environment.
    Do not reinterpret other device namespaces.
    """
    value = os.fspath(path)
    prefix = "\\\\?\\"
    if value.startswith(prefix):
        tail = value[len(prefix):]
        if tail[:4].casefold() == "unc\\":
            return "\\\\" + tail[4:]
        if len(tail) >= 3 and tail[0].isalpha() and tail[1:3] == ":\\":
            return tail
    return value


class ModeEngineProcess:
    def __init__(self, artifact: Path, data: Path, *, port: int = 0, require_portable: bool = False):
        self.artifact = artifact.resolve()
        self.data = data.resolve()
        if self.data == self.artifact or self.artifact in self.data.parents or self.data in self.artifact.parents:
            raise ValueError('Engine data must not overlap the staged program')
        if port not in (0, 48765):
            raise ValueError('Use the isolated ephemeral port or the dedicated PLA mode port')
        self.port = port
        self.require_portable = require_portable
        self.child: subprocess.Popen | None = None
        self.control: tempfile.TemporaryDirectory | None = None
        self.ready: dict | None = None

    def _verify(self):
        metadata = json.loads((self.artifact/'PLA_COS_BACKEND_STAGE.json').read_text(encoding='utf-8'))
        if metadata['upstream_commit'] != 'ebbf2ba70da9ff79e6e98af772acf7556b36f907' or metadata['requires_installed_cos'] is not False:
            raise ValueError('Unexpected mode engine artifact')
        if self.require_portable and (metadata.get('portable') is not True or metadata.get('plan') is not True):
            raise ValueError('Installed mode engine must use a portable plan resource')
        app = self.artifact/'app'
        for name, digest in metadata['app_sha256'].items():
            target = (app/name).resolve()
            if app not in target.parents or not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                raise ValueError('Mode engine artifact verification failed')
        if metadata.get('portable') is True:
            if metadata.get('electron') != 'runtime/electron.exe' or metadata.get('locked_dependencies') != 'app/node_modules':
                raise ValueError('Unexpected portable resource paths')
            electron=(self.artifact/'runtime/electron.exe').resolve()
            deps=(app/'node_modules').resolve()
            if self.artifact not in electron.parents or app not in deps.parents:
                raise ValueError('Portable resource escaped its directory')
            hashes=metadata['packaged_files_sha256']
            actual={p.relative_to(self.artifact).as_posix() for p in self.artifact.rglob('*') if p.is_file()}
            if actual != set(hashes)|{'PLA_COS_BACKEND_STAGE.json'}:
                raise ValueError('Portable resource inventory mismatch')
            for name,digest in hashes.items():
                target=(self.artifact/name).resolve()
                if self.artifact not in target.parents or not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest()!=digest:
                    raise ValueError('Portable resource verification failed')
        else:
            electron = Path(metadata['electron']).resolve()
            deps = Path(metadata['locked_dependencies']).resolve()
            if deps not in electron.parents:
                raise ValueError('Isolated locked runtime dependencies missing')
        if not electron.is_file() or not deps.is_dir() or (app/'node_modules').resolve()!=deps:
            raise ValueError('Isolated locked runtime dependencies missing')
        return app, electron, deps

    def start(self, timeout: float = 45) -> dict:
        if self.child and self.child.poll() is None:
            raise RuntimeError('Mode engine already running')
        if self.child:
            self.stop()
        app, electron, deps = self._verify()
        env = os.environ.copy()
        for key in ('ELECTRON_RUN_AS_NODE','NODE_OPTIONS','CLF_BRIDGE_PORTS'):
            env.pop(key,None)
        self.control=tempfile.TemporaryDirectory(prefix='pla-mode-control-')
        env.update(PLA_MODE_ENGINE_DEV='1', PLA_MODE_ENGINE_DATA=_electron_path(self.data), PLA_MODE_ENGINE_PORT=str(self.port), NODE_PATH=_electron_path(deps), PLA_MODE_ENGINE_CONTROL=_electron_path(self.control.name), PLA_MODE_ENGINE_PARENT=str(os.getpid()))
        self.ready=None
        try:
            self.child=subprocess.Popen([_electron_path(electron),_electron_path(app),'--disable-gpu'],cwd=_electron_path(deps.parent),env=env,
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        except BaseException:
            self.control.cleanup(); self.control=None
            raise
        deadline=time.monotonic()+timeout
        try:
            while time.monotonic()<deadline:
                control=Path(self.control.name)
                if (control/'startup_failed.json').is_file():
                    result=json.loads((control/'startup_failed.json').read_text(encoding='utf-8'))
                    raise RuntimeError('Mode engine startup: '+str(result.get('reason','failed')))
                if (control/'ready.json').is_file():
                    result=json.loads((control/'ready.json').read_text(encoding='utf-8'))
                    if not result.get('secureStorage') or not isinstance(result.get('port'),int) or (self.port and result['port']!=self.port):
                        raise RuntimeError('Invalid mode engine readiness')
                    self.ready=result; return result
                if self.child.poll() is not None: raise RuntimeError(f'Mode engine exited ({self.child.returncode})')
                time.sleep(.1)
            raise TimeoutError('Mode engine startup timed out')
        except BaseException:
            self.stop(); raise

    def stop(self, timeout: float=15) -> bool:
        child=self.child
        if not child: return True
        graceful=False
        try:
            if child.poll() is None:
                if self.control: (Path(self.control.name)/'stop').touch()
                try: child.wait(timeout=timeout); graceful=child.returncode==0
                except subprocess.TimeoutExpired: child.terminate();child.wait(timeout=5)
            else: graceful=child.returncode==0
        finally:
            # Keep ownership if even forced termination fails; a later stop
            # can retry rather than orphaning the child or starting another.
            if child.poll() is not None:
                if self.control: self.control.cleanup();self.control=None
                self.child=None;self.ready=None
        return graceful
