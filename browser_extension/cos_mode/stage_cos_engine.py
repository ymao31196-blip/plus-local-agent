"""Materialize a pinned CoS source baseline and a minimal isolated-world port.

This is deliberately a development stage, not an installed extension, desktop
application, or new mode driver. Only a committed upstream archive is used.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

PIN = '256e81b952c2ab61dc7884283d9162055fe0bcd2'
VERSION = '2.1.55'
SUPPORTED_BASELINES = {
    '2.1.55': PIN,
    '2.1.56': 'ebbf2ba70da9ff79e6e98af772acf7556b36f907',
}
HERE = Path(__file__).resolve().parent
DEFAULT_OUTPUT = HERE.parent / 'build' / f'cos-mode-{VERSION}-{PIN[:8]}'
ANCHOR = '  function menuView() {'
HOOK = '''  // PLA presentation port; CoS still owns every mode action and all state.
  Object.defineProperty(globalThis, 'PLA_COS_MODE_PORT', {
    value: createPlaCosModePort({
      composerChat, configuration: () => goalConfig,
      connected: () => status.connected === true && status.paired === true,
      eligible: () => !desktopDecisionChat(),
      usable: goalUsable, phase: () => goalPhase,
      reason: () => goalError || objectiveError || '', setMode, saveObjective
    }), configurable: false
  });

'''


def git(repo: Path, *args: str) -> str:
    return subprocess.run(['git', '-C', str(repo), *args], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, encoding='utf-8').stdout.strip()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stage(repo: Path, output: Path, version: str = VERSION) -> dict:
    repo, output = repo.resolve(), output.resolve()
    pin = SUPPORTED_BASELINES[version]
    if git(repo, 'rev-parse', pin + '^{commit}') != pin:
        raise RuntimeError('Pinned upstream commit is unavailable')
    if output.exists():
        raise FileExistsError(f'Refusing to overwrite an existing stage: {output}')
    if output == repo or repo in output.parents:
        raise ValueError('The reference repository must stay read-only')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='cos-stage-') as temp:
        temp = Path(temp)
        archive = temp / 'upstream.zip'
        subprocess.run(['git', '-C', str(repo), 'archive', '--format=zip',
                        f'--output={archive}', pin], check=True)
        tree = temp / 'tree'
        tree.mkdir()
        with zipfile.ZipFile(archive) as source:
            for entry in source.infolist():
                target = (tree / entry.filename).resolve()
                if tree.resolve() not in target.parents and target != tree.resolve():
                    raise ValueError('Unsafe archive entry')
            source.extractall(tree)
        package = json.loads((tree / 'package.json').read_text(encoding='utf-8'))
        if package['version'] != version or package['license'] != 'MIT':
            raise RuntimeError('Upstream version/license mismatch')
        # Keep the entire upstream dependency graph intact. This records the
        # exact source before the small, auditable presentation hook is added.
        unchanged = [
            'src/main/goal.ts', 'src/main/session/input.ts', 'src/main/session/store.ts',
            'src/main/session/finish.ts', 'src/main/bridge.ts', 'src/shared/goal.ts',
            'extension/background.js', 'extension/chatgpt-dom.js', 'extension/fiber.js',
            'LICENSE'
        ]
        original = {name: sha(tree / name) for name in unchanged}
        manifest_file = tree / 'extension' / 'manifest.json'
        content = tree / 'extension' / 'content.js'
        # Use byte operations so the original file's line endings are retained.
        raw = content.read_bytes()
        anchor = ANCHOR.encode()
        if raw.count(anchor) != 1 or b'PLA_COS_MODE_PORT' in raw:
            raise RuntimeError('Expected a unique, unmodified UI anchor')
        original_content = sha(content)
        content.write_bytes(raw.replace(anchor, HOOK.encode() + anchor, 1))
        shutil.copyfile(HERE / 'mode_port.js', tree / 'extension' / 'pla-mode-port.js')
        manifest = json.loads(manifest_file.read_text(encoding='utf-8'))
        original_manifest = sha(manifest_file)
        bundles = [item for item in manifest['content_scripts'] if 'content.js' in item.get('js', [])]
        if len(bundles) != 1 or bundles[0].get('world', 'ISOLATED') != 'ISOLATED':
            raise RuntimeError('Unexpected upstream content-script ownership')
        bundle = bundles[0]['js']
        bundle.insert(bundle.index('content.js'), 'pla-mode-port.js')
        manifest_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        if any(sha(tree / name) != digest for name, digest in original.items()):
            raise RuntimeError('Core source unexpectedly changed')
        record = {
            'upstream_commit': pin, 'upstream_version': version, 'license': 'MIT',
            'status': 'development_only_not_installed', 'unchanged_core_sha256': original,
            'presentation_patch': {'extension/content.js': original_content,
                                   'extension/manifest.json': original_manifest},
            'patched_sha256': {name: sha(tree / name) for name in
                               ['extension/content.js', 'extension/manifest.json', 'extension/pla-mode-port.js']},
            'limitations': ['Not an installed PLA extension', 'CoS backend and pairing still required',
                            'Plan is not exposed by the native page port', 'PLA UI/monitor wiring not switched']
        }
        (tree / 'PLA_COS_STAGE.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
        # Publish only after every invariant passed; never alter the upstream repository.
        tree.rename(output)
    return record


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument('--version', choices=SUPPORTED_BASELINES, default=VERSION)
    args = parser.parse_args()
    print(json.dumps(stage(args.reference, args.output, args.version), indent=2))
