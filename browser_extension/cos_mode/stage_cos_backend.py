"""Build an independent, no-window mode backend from the pinned CoS source.

This is a development artifact, not a product installer. The locked Electron
and Node dependencies in the isolated checkout are reused, not the installed
CoS application or its user data. Engine policy is untouched; only the loopback
bridge identity and allowed extension origin are narrowed.
"""
import argparse, json, re, shutil, subprocess, tempfile, zipfile
from pathlib import Path
from stage_cos_engine import HERE, SUPPORTED_BASELINES, sha, git
from stage_cos_peer import PLA_ID, read_json, write_json, verify
from stage_cos_single import change

PIN = SUPPORTED_BASELINES['2.1.56']
PORT = 48765
BRAND = 'pla-cos-mode-engine'


def stage(checkout, single, output, *, plan=False):
    checkout, single, output = map(Path.resolve, (checkout, single, output))
    if git(checkout,'rev-parse','HEAD') != PIN or output.exists():
        raise ValueError('Expected pinned checkout and new output')
    if checkout in output.parents or single in output.parents or output == (HERE.parent / 'extension').resolve():
        raise ValueError('Keep original checkout and extension untouched')
    old = read_json(single / 'PLA_COS_SINGLE_STAGE.json')
    if old['upstream_commit'] != PIN or old['extension_count'] != 1:
        raise ValueError('Unexpected single-extension stage')
    verify(single/'extension',old['sha256'])
    deps=checkout/'node_modules'
    electron=deps/'electron'/'dist'/'electron.exe'
    if not electron.is_file() or not (deps/'esbuild'/'lib'/'main.js').is_file():
        raise ValueError('Install locked source dependencies first')
    output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent,prefix='pla-mode-backend-') as td:
        td=Path(td); artifact=td/'artifact'; source=artifact/'source'; app=artifact/'app'; ext=artifact/'extension'
        source.mkdir(parents=True); app.mkdir()
        archive=td/'original.zip'
        subprocess.run(['git','-C',str(checkout),'archive','--format=zip',f'--output={archive}',PIN,'src/main','src/shared','LICENSE','package.json','package-lock.json'],check=True)
        with zipfile.ZipFile(archive) as z:
            if any(source.resolve() not in (source/e.filename).resolve().parents for e in z.infolist()):
                raise ValueError('Archive escaped source directory')
            z.extractall(source)
        original={p.relative_to(source).as_posix():sha(p) for p in source.rglob('*') if p.is_file()}
        bridge=source/'src/main/bridge.ts'; text=bridge.read_text(encoding='utf-8')
        text=change(text,"if (origin.startsWith('chrome-extension://') || origin.startsWith('moz-extension://')) return { ok: true, origin };",f"if (origin === 'chrome-extension://{PLA_ID}') return {{ ok: true, origin }};")
        text=change(text,"app: 'chat-on-steroids',",f"app: '{BRAND}',")
        text=change(text,"if (route === '/pair' && req.method === 'POST') {",f"if (route === '/pair' && req.method === 'POST') {{\n    if (origin !== 'chrome-extension://{PLA_ID}') return json(res, 403, {{ error: 'forbidden_origin' }}, null);")
        bridge.write_text(text,encoding='utf-8',newline='\n')
        entry=source/'src/main/pla-mode-sidecar.ts';shutil.copy2(HERE/'sidecar_main.ts',entry)
        if plan:
            import stage_cos_plan
            stage_cos_plan.backend(source, entry)
        shutil.copy2(HERE/'sidecar_launcher.cjs',app/'main.cjs');shutil.copy2(source/'LICENSE',app/'CoS-LICENSE')
        write_json(app/'package.json',{'name':'pla-mode-engine','version':'2.1.56','private':True,'main':'main.cjs'})
        build_opts={'entryPoints':[str(entry)],'outfile':str(app/'engine.cjs'),'bundle':True,'platform':'node','format':'cjs','target':'node22','packages':'external','logLevel':'warning','metafile':True}
        builder="const fs=require('node:fs');const b=require(process.argv[1]);const r=b.buildSync(JSON.parse(process.argv[2]));fs.writeFileSync(process.argv[3],JSON.stringify(r.metafile,null,2));"
        subprocess.run(['node','-e',builder,str(deps/'esbuild/lib/main.js'),json.dumps(build_opts),str(artifact/'bundle-inputs.json')],check=True,cwd=source)
        boundaries={'src/main/bridge.ts'} | ({'src/main/session/input.ts'} if plan else set())
        for name,digest in original.items():
            if name not in boundaries and sha(source/name)!=digest: raise ValueError(f'Engine source drift: {name}')
        shutil.copytree(single/'extension',ext)
        bg=ext/'background.js'; text=bg.read_text(encoding='utf-8'); text,n=re.subn(r'const PORTS = \[[^\]\r\n]+\];',f'const PORTS = [{PORT}];',text)
        if n!=1: raise ValueError('Unexpected discovery ports')
        text=change(text,"body.app === 'chat-on-steroids'",f"body.app === '{BRAND}'")
        text=change(text,"['port', 'token', 'disconnected', 'deferredRevivals'","['plaModePort', 'plaModeToken', 'plaModeDisconnected', 'deferredRevivals'")
        text=change(text,"port = typeof stored.port === 'number' ? stored.port : null;",'port = PORTS.includes(stored.plaModePort) ? stored.plaModePort : null;')
        text=change(text,"token = typeof stored.token === 'string' ? stored.token : null;","token = typeof stored.plaModeToken === 'string' ? stored.plaModeToken : null;")
        text=change(text,"disconnected = stored.disconnected === true;","disconnected = stored.plaModeDisconnected === true;")
        text=change(text,"chrome.storage.local.set({ port, token, disconnected });","chrome.storage.local.set({ plaModePort:port, plaModeToken:token, plaModeDisconnected:disconnected });")
        bg.write_text(text,encoding='utf-8',newline='\n')
        manifest=read_json(ext/'manifest.json');manifest['host_permissions']=[p for p in manifest['host_permissions'] if not p.startswith('http://127.0.0.1:')]+[f'http://127.0.0.1:{PORT}/*']
        write_json(ext/'manifest.json',manifest)
        if plan: stage_cos_plan.extension(ext)
        write_json(artifact/'PLA_COS_BACKEND_STAGE.json',{'status':'development_only_not_installed','upstream_commit':PIN,'upstream_version':'2.1.56','app':BRAND,'port':PORT,'extension_count':1,'backend_source_count':len(original),'backend_original_sha256':original,'bridge_boundary_sha256':sha(bridge),'app_sha256':{p.relative_to(app).as_posix():sha(p) for p in app.rglob('*') if p.is_file()},'extension_sha256':{p.relative_to(ext).as_posix():sha(p) for p in ext.rglob('*') if p.is_file()},'locked_dependencies':str(deps),'electron':str(electron),'requires_installed_cos':False,'live_acceptance':False})
        if plan:
            metadata=read_json(artifact/'PLA_COS_BACKEND_STAGE.json'); metadata.update(plan=True, boundary_sha256={name:sha(source/name) for name in sorted(boundaries)})
            write_json(artifact/'PLA_COS_BACKEND_STAGE.json',metadata)
        # Electron's Windows GUI runtime does not reliably honor NODE_PATH.
        # Development-only junction to the lockfile-installed dependency tree;
        # release packaging must copy/bundle these dependencies instead.
        subprocess.run(['node','-e',"require('node:fs').symlinkSync(process.argv[1],process.argv[2],'junction')",str(deps),str(app/'node_modules')],check=True)
        artifact.rename(output)
    return output


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ['checkout','single','output']:p.add_argument('--'+key,required=True,type=Path)
    p.add_argument('--plan',action='store_true')
    a=p.parse_args(); print(stage(a.checkout,a.single,a.output,plan=a.plan))
