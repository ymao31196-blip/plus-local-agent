# Run from the repository root with the isolated packaging interpreter.
from pathlib import Path
import os
import sys
# The packager may itself be launched through a running PLA Desktop session.
# Remove that frozen installation from Python and DLL lookup before importing
# PyInstaller hooks; otherwise its _tkinter.pyd/Tcl data can contaminate this build.
inherited_pythonpath = os.environ.get("PYTHONPATH", "")
installed_resource_roots = []
for inherited_entry in inherited_pythonpath.split(os.pathsep):
    if not inherited_entry:
        continue
    candidate = Path(inherited_entry).resolve()
    if candidate.name.casefold() == "_internal" and candidate.parent.name.casefold() == "runtime":
        installed_resource_roots.append(candidate.parent.parent)


def _inside_installed_resources(value):
    try:
        candidate = Path(value).resolve()
    except (OSError, RuntimeError):
        return False
    return any(candidate == resource_root or resource_root in candidate.parents
               for resource_root in installed_resource_roots)


sys.path = [entry for entry in sys.path
            if not _inside_installed_resources(entry or os.getcwd())]
remaining_pythonpath = [entry for entry in inherited_pythonpath.split(os.pathsep)
                        if entry and not _inside_installed_resources(entry)]
if remaining_pythonpath:
    os.environ["PYTHONPATH"] = os.pathsep.join(remaining_pythonpath)
else:
    os.environ.pop("PYTHONPATH", None)
path_entries = os.environ.get("PATH", "").split(os.pathsep)
os.environ["PATH"] = os.pathsep.join(
    entry for entry in path_entries
    if not entry or not _inside_installed_resources(entry)
)
os.environ.pop("PYTHONHOME", None)
for inherited_tk_path in ("TCL_LIBRARY", "TK_LIBRARY"):
    os.environ.pop(inherited_tk_path, None)

conda_dlls = Path(sys.base_prefix) / "Library" / "bin"
if conda_dlls.is_dir():
    os.environ["PATH"] = str(conda_dlls) + os.pathsep + os.environ.get("PATH", "")

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

root = Path(SPECPATH).parents[1]
sys.path.insert(0, str(root / 'src'))
datas, binaries, hiddenimports = [], [], []
for package in ('fastmcp', 'mcp', 'mcp_types'):
    d, b, h = collect_all(package, filter_submodules=lambda name: '.cli' not in name)
    datas += d
    binaries += b
    hiddenimports += h
for package in ('desktop_runtime', 'execution', 'capabilities', 'routing', 'runtime',
                'hooks', 'transactions', 'project', 'artifacts', 'browser', 'agent',
                'provider', 'tooling', 'host', 'diagnostics', 'mcp_runtime'):
    hiddenimports += collect_submodules(package)
datas += copy_metadata('fastmcp') + copy_metadata('mcp')
# Windows-local pet is a managed GUI role of the frozen Desktop runtime.
# Explicitly bundle Tkinter and its _tkinter/Tcl-Tk dependencies.
hiddenimports += ['tkinter', '_tkinter', 'pypdf', 'runtime.web_api']
a = Analysis([str(root / 'src/desktop_runtime/entry.py')], pathex=[str(root / 'src')],
             binaries=binaries, datas=datas, hiddenimports=hiddenimports,
             hookspath=[], runtime_hooks=[], excludes=['pytest', 'IPython', 'numpy', 'pandas'])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='pla-runtime',
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False, console=True)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='pla-runtime')
