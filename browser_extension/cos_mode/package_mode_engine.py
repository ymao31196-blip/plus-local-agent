"""Materialize a relocatable PLA mode-engine resource from a verified stage.

No network or npm install; copy the pinned installed lockfile production
packages and the complete pinned Windows Electron distribution. No junction,
development dependency tree, unrelated user files, or existing CoS install.
"""
import argparse
import json
from pathlib import Path
import shutil
import tempfile
from stage_cos_engine import sha, SUPPORTED_BASELINES
from stage_cos_peer import read_json, write_json, verify


def package(stage, output):
    stage, output=stage.resolve(), output.resolve()
    if output.exists() or stage in output.parents or output in stage.parents:
        raise ValueError('Expected independent new resource destination')
    manifest=read_json(stage/'PLA_COS_BACKEND_STAGE.json')
    if manifest['upstream_commit']!=SUPPORTED_BASELINES['2.1.56'] or not manifest.get('plan') or manifest['requires_installed_cos'] is not False:
        raise ValueError('Expected pinned phase 7 plan artifact')
    verify(stage/'app',manifest['app_sha256']); verify(stage/'extension',manifest['extension_sha256'])
    # Source archive lockfile has already been hash checked by stage builder.
    lock=stage/'source/package-lock.json'; pkg=stage/'source/package.json'
    for name in ('package-lock.json','package.json'):
        if sha(stage/'source'/name)!=manifest['backend_original_sha256'][name]: raise ValueError('Source lockfile drift')
    locked=read_json(lock)['packages']; deps=Path(manifest['locked_dependencies']).resolve()
    electron=Path(manifest['electron']).resolve()
    if electron!=deps/'electron/dist/electron.exe' or (stage/'app/node_modules').resolve()!=deps:
        raise ValueError('Unexpected runtime paths')
    if (electron.parent/'version').read_text().strip().lstrip('v')!=locked['node_modules/electron']['version']:
        raise ValueError('Electron version differs from lockfile')
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='pla-portable-mode-') as tmp:
        root=Path(tmp)/'resource'; app=root/'app'; app.mkdir(parents=True)
        for name in manifest['app_sha256']:
            destination=app/name; destination.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(stage/'app'/name,destination)
        shutil.copy2(lock,root/'CoS-package-lock.json');shutil.copy2(pkg,root/'CoS-package.json')
        shutil.copytree(stage/'extension',root/'extension');shutil.copytree(electron.parent,root/'runtime')
        included=[]; omitted=[]
        for name,row in sorted(locked.items()):
            if not name.startswith('node_modules/') or row.get('dev'): continue
            if not (deps.parent/name).is_dir():
                if not row.get('optional') and not row.get('devOptional'): raise ValueError(f'Missing locked production package: {name}')
                omitted.append(name); continue
            source=deps.parent/name; destination=app/name
            if deps not in source.resolve().parents or source.is_symlink() or row.get('link'):
                raise ValueError(f'Unexpected linked package: {name}')
            if read_json(source/'package.json')['version']!=row['version']: raise ValueError(f'Package version drift: {name}')
            # Nested production packages are copied from their own lockfile rows.
            shutil.copytree(source,destination,ignore=shutil.ignore_patterns('node_modules'),dirs_exist_ok=True)
            included.append(name)
        hashes={p.relative_to(root).as_posix():sha(p) for p in root.rglob('*') if p.is_file()}
        metadata={**manifest,'status':'portable_candidate_not_installed','portable':True,
            'locked_dependencies':'app/node_modules','electron':'runtime/electron.exe','packaged_files_sha256':hashes,
            'production_packages':included,'missing_platform_optional':omitted}
        write_json(root/'PLA_COS_BACKEND_STAGE.json',metadata)
        root.rename(output)
    return {'output':str(output),'packages':len(included),'files':len(hashes),'bytes':sum(p.stat().st_size for p in output.rglob('*') if p.is_file())}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__); parser.add_argument('--stage',type=Path,required=True); parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args(); print(json.dumps(package(args.stage,args.output)))
