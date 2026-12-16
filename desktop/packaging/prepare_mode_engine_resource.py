"""Explicitly stage a verified, relocatable candidate mode-engine resource.

Do not remove/replace an existing resource behind the user's back. A repeated
build of the same verified artifact can reuse it; different artifacts require
an empty generated target. No network or installed application is accessed.
"""
import argparse
from pathlib import Path
import shutil
import sys
import tempfile
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from desktop_runtime.mode_engine import ModeEngineProcess


def verified(resource):
    unused=Path(tempfile.gettempdir())/('pla-package-verify-'+uuid.uuid4().hex)
    ModeEngineProcess(resource,unused,require_portable=True)._verify()


def prepare(source, output):
    source,output=source.resolve(),output.resolve()
    if source==output or source in output.parents or output in source.parents:
        raise ValueError('Source and generated resource must not overlap')
    verified(source)
    if output.exists():
        if (output/'PLA_COS_BACKEND_STAGE.json').read_bytes()!=(source/'PLA_COS_BACKEND_STAGE.json').read_bytes():
            raise ValueError('Different generated mode-engine resource already exists; use an empty target')
        verified(output);return output
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='mode-resource-') as tmp:
        copied=Path(tmp)/'resource'; shutil.copytree(source,copied);verified(copied);copied.rename(output)
    return output


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();print(prepare(a.source,a.output))
