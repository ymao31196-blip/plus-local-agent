"""Fixed optional-component installer using reviewed specs and private environments."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tomllib
import zipfile
import urllib.request

from desktop_runtime.components import ComponentProject, PROVIDER_ID
from desktop_runtime.config import atomic_write

UV_SHA256 = '1e9d1e0a766024a212d165dc67db2d7f71831a5ff4bb60ab7e6863391871c1d5'
UV_ARCHIVE_SHA256 = '7c38608c8a18ee137d748a1773053b07ec8f3a30fab49aebaa6f4e4efeceb019'
UV_URL = 'https://releases.astral.sh/github/uv/releases/download/0.12.24/uv-x86_64-pc-windows-msvc.zip'
PYTHON_VERSION = '3.11.9'
SKILL_LIBRARY_WHEEL_NAME = 'chatgpt_skill_library-0.5.1-py3-none-any.whl'
SKILL_LIBRARY_WHEEL_SHA256 = 'cbaaaeb1cf5146198a386990b7ec895e36abbd92b61a18f2dc0b5649d84333d1'


def bundled_skill_package(resources):
    """Resolve a pinned shipped wheel without consulting user Skill directories."""
    root = Path(resources).resolve()
    path = root / 'provider-assets' / 'packages' / SKILL_LIBRARY_WHEEL_NAME
    if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
        raise ValueError('Reviewed Skill Library wheel missing; repair PLA Desktop or use an advanced local package')
    if hashlib.sha256(path.read_bytes()).hexdigest() != SKILL_LIBRARY_WHEEL_SHA256:
        raise ValueError('Reviewed Skill Library wheel hash mismatch; installation refused')
    return validate_skill_package(str(path))


def validate_skill_package(raw):
    if not raw:
        raise ValueError('Select the reviewed Skill Library v0.5.1 source or wheel')
    path = Path(raw)
    if not path.is_absolute() or str(path).startswith(('\\\\', '//')):
        raise ValueError('Select an absolute local package path')
    path = path.resolve()
    if path.is_dir():
        metadata = tomllib.loads((path / 'pyproject.toml').read_text(encoding='utf-8'))['project']
        if metadata.get('name') != 'chatgpt-skill-library' or metadata.get('version') != '0.5.1':
            raise ValueError('Expected chatgpt-skill-library v0.5.1')
        if not (path / 'src/skill_library/server.py').is_file():
            raise ValueError('Skill Library server source is missing')
    elif path.is_file() and path.suffix == '.whl':
        from email.parser import Parser
        with zipfile.ZipFile(path) as archive:
            names = [name for name in archive.namelist() if name.endswith('.dist-info/METADATA')]
            if len(names) != 1:
                raise ValueError('Invalid Skill Library wheel metadata')
            metadata = Parser().parsestr(archive.read(names[0]).decode())
        if metadata.get('Name') != 'chatgpt-skill-library' or metadata.get('Version') != '0.5.1':
            raise ValueError('Expected chatgpt-skill-library v0.5.1 wheel')
    else:
        raise ValueError('Skill Library package was not found')
    return path


def package_sha256(path):
    if path.is_file():
        return hashlib.sha256(path.read_bytes()).hexdigest()
    excluded = {'.git', '.cache', '.pytest_cache', '__pycache__', 'build', 'dist', '.venv'}
    digest = hashlib.sha256()
    count = total = 0
    for item in sorted(path.rglob('*')):
        relative = item.relative_to(path)
        if any(part in excluded for part in relative.parts):
            continue
        if item.is_symlink() or not item.resolve().is_relative_to(path):
            raise ValueError('Selected source package contains an external linked path')
        if item.is_file():
            count += 1
            total += item.stat().st_size
            if count > 5000 or total > 100_000_000:
                raise ValueError('Selected Skill Library source package is unexpectedly large')
            digest.update(relative.as_posix().encode())
            digest.update(b'\0')
            digest.update(hashlib.sha256(item.read_bytes()).digest())
    return digest.hexdigest()


class ComponentInstaller:
    def __init__(self, data, resources):
        self.project = ComponentProject(data, resources)
        self.resources = resources.resolve()
        self.uv = self.project.root / 'tools/uv.exe'
        self.env = {key: value for key, value in os.environ.items()
                    if not key.startswith(('UV_', 'PIP_', 'PYTHON', 'VIRTUAL_ENV', 'CONDA_'))}
        self.env.update(UV_PYTHON_INSTALL_DIR=str(data / 'components/managed-python'),
                        UV_CACHE_DIR=str(data / 'cache/uv'), UV_NO_CONFIG='1', UV_NO_PROJECT='1',
                        UV_INDEX_URL='https://pypi.org/simple',
                        PATH=str(self.resources) + os.pathsep + str(self.resources / 'node-runtime') + os.pathsep + self.env.get('PATH', ''))

    def plan(self, provider_id, skill_package=None):
        if not isinstance(provider_id, str) or not PROVIDER_ID.fullmatch(provider_id):
            raise ValueError('Invalid provider ID')
        from desktop_runtime.custom_packages import get_spec_paths
        present = get_spec_paths(self.project, provider_id)
        if not present:
            raise ValueError('No reviewed bundled installer spec exists for this provider')
        package = (validate_skill_package(skill_package) if skill_package
                   else bundled_skill_package(self.resources)) if provider_id == 'skill-library' else None
        if skill_package and provider_id != 'skill-library':
            raise ValueError('A local package is accepted only for Skill Library')
        # Include the reviewed WPS and Enhancement engines in the Office plan.
        deps = [self.plan(name) for name in ('office-enhancement', 'wps-office')] if provider_id == 'office' else []
        from provider.source_provider_setup import load_source_spec, reviewed_source_patches
        source_spec = next((path for path in present if path.name.endswith('.source.json')), None)
        patch_hashes = []
        if source_spec is not None:
            patch_hashes = reviewed_source_patches(
                self.resources / 'provider-assets', provider_id, load_source_spec(source_spec))
        return {'provider_id': provider_id, 'python_version': PYTHON_VERSION,
                'patch_hashes': patch_hashes,
                'environment': str((self.resources if provider_id == 'browser' else self.project.root) / f'.provider_envs/{provider_id}'),
                'bundled_component': provider_id == 'browser',
                'specs': [{'name': path.name, 'content': path.read_text(encoding='utf-8'),
                           'sha256': hashlib.sha256(path.read_bytes()).hexdigest()} for path in present],
                'skill_package': str(package) if package else None,
                'skill_package_origin': ('local' if skill_package else 'bundled') if package else None,
                'skill_package_sha256': package_sha256(package) if package else None,
                'dependencies': deps,
                 'installer_tool': {'name': 'uv', 'version': '0.12.24', 'source': UV_URL,
                                   'archive_sha256': UV_ARCHIVE_SHA256, 'download_on_demand': True} if provider_id != 'browser' else None,
                'installs_into_private_data': provider_id != 'browser', 'activates_provider': False,
                 'source': 'bundled' if present[0].is_relative_to(self.resources) else 'user_custom'}

    @staticmethod
    def _compare_plans(current, installed, mismatches, unknown):
        provider_id = current['provider_id']
        if not isinstance(installed, dict):
            mismatches.append(f'{provider_id}:receipt_missing')
            return
        for field in ('provider_id', 'python_version', 'source',
                      'skill_package_sha256', 'skill_package_origin'):
            if field not in installed:
                if current.get(field) is not None:
                    unknown.append(f'{provider_id}:{field}_unrecorded')
            elif current.get(field) != installed.get(field):
                mismatches.append(f'{provider_id}:{field}_changed')
        # Exact raw bytes remain bound into the approval digest. A receipt's
        # dependency meaning, however, must not drift just because CRLF became LF.
        def normalized_specs(plan):
            return {row['name']: row['content'].replace('\r\n', '\n')
                    for row in plan['specs']}
        if 'specs' not in installed:
            unknown.append(f'{provider_id}:specs_unrecorded')
        elif normalized_specs(current) != normalized_specs(installed):
            mismatches.append(f'{provider_id}:specs_changed')
        hashes = current.get('patch_hashes', [])
        if hashes and 'patch_hashes' not in installed:
            unknown.append(f'{provider_id}:patch_hashes_unrecorded')
        elif hashes != installed.get('patch_hashes', []):
            mismatches.append(f'{provider_id}:patch_content_changed')
        previous = {item.get('provider_id'): item for item in installed.get('dependencies', [])
                    if isinstance(item, dict)}
        if set(previous) != {item['provider_id'] for item in current['dependencies']}:
            mismatches.append(f'{provider_id}:dependencies_changed')
        for dependency in current['dependencies']:
            ComponentInstaller._compare_plans(dependency, previous.get(dependency['provider_id']),
                                              mismatches, unknown)

    def _read_receipt(self, provider_id):
        path = self.project.root / 'receipts' / f'{provider_id}.json'
        if not path.is_file():
            return None
        if path.is_symlink() or not path.resolve().is_relative_to(self.project.root):
            raise ValueError('Invalid component receipt path')
        result = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(result, dict) or result.get('status') != 'installed':
            raise ValueError('Invalid component installation receipt')
        return result

    def _check_installed_sources(self, plan, receipt, mismatches, unknown):
        provider_id = plan['provider_id']
        source_spec = next((row for row in plan['specs']
                            if row['name'].endswith('.source.json')), None)
        if source_spec is not None:
            from provider.source_provider_setup import _safe_relative
            root = _safe_relative(self.project.root / '.provider_sources', provider_id,
                                  'provider cache')
            root.relative_to(self.project.root.resolve())
            expected_entry = json.loads(source_spec['content'])
            entry = _safe_relative(_safe_relative(root, expected_entry.get('package_subdir', '.'),
                                                 'package_subdir'),
                                   expected_entry['entrypoint'], 'entrypoint')
            if not entry.is_file():
                mismatches.append(f'{provider_id}:entrypoint_missing')
            records = receipt.get('source_integrity')
            if not isinstance(records, list) or not records or len(records) > 2000:
                unknown.append(f'{provider_id}:source_integrity_unrecorded')
            else:
                entry_relative = entry.relative_to(root).as_posix()
                seen = set()
                for record in records:
                    relative, digest = record['path'], record['sha256']
                    if relative in seen or (digest is not None and
                            not re.fullmatch(r'[0-9a-f]{64}', digest)):
                        raise ValueError('Invalid source integrity receipt')
                    seen.add(relative)
                    path = _safe_relative(root, relative, 'receipt source file')
                    if digest is None:
                        matches = not path.exists()
                    else:
                        matches = path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == digest
                    if not matches:
                        mismatches.append(f'{provider_id}:source_files_changed')
                if entry_relative not in seen:
                    mismatches.append(f'{provider_id}:entrypoint_missing')
        for dependency in plan['dependencies']:
            dependency_id = dependency['provider_id']
            installed = self._read_receipt(dependency_id)
            if installed is None:
                mismatches.append(f'{dependency_id}:receipt_missing')
                continue
            self._compare_plans(dependency, installed, mismatches, unknown)
            self._check_installed_sources(dependency, installed, mismatches, unknown)

    def pending_source_recovery(self, provider_id):
        """A marker is evidence of an unfinished swap, not an installed version."""
        from provider.source_provider_setup import _source_promotion_journal
        sources = self.project.root / '.provider_sources'
        if not sources.resolve().is_relative_to(self.project.root.resolve()):
            raise ValueError('Provider source cache escapes private data')
        pending = []
        for item in sorted(installation_conflict_ids(provider_id)):
            if not PROVIDER_ID.fullmatch(item):
                raise ValueError('Invalid provider ID')
            journal = _source_promotion_journal(sources / item)
            if journal.exists() or journal.is_symlink():
                pending.append(item)
        return pending

    def pending_environment_recovery(self, provider_id):
        from desktop_runtime.installation_transaction import pending_transactions
        return pending_transactions(self.project.root, installation_conflict_ids(provider_id))

    def receipt_status(self, provider_id):
        """Read-only installation evidence; independent of MCP connection state."""
        if not isinstance(provider_id, str) or not PROVIDER_ID.fullmatch(provider_id):
            return {'state': 'unverified', 'update_required': False, 'reasons': ['invalid_provider_id']}
        if provider_id == 'browser':
            return {'state': 'bundled', 'update_required': False, 'reasons': []}
        try:
            groups = self.pending_environment_recovery(provider_id)
            if groups:
                return {'state': 'update_required', 'update_required': True,
                        'reasons': [f'{item}:environment_recovery_pending' for item in groups]}
            pending = self.pending_source_recovery(provider_id)
            if pending:
                return {'state': 'update_required', 'update_required': True,
                        'reasons': [f'{item}:source_recovery_pending' for item in pending]}
            receipt = self._read_receipt(provider_id)
            if receipt is None:
                return {'state': 'not_recorded', 'update_required': False, 'reasons': []}
            mismatches, unknown = [], []
            plan = self.plan(provider_id)
            if provider_id == 'skill-library' and receipt.get('skill_package_origin') == 'local':
                # Do not repeatedly read a user-selected source tree in status polling.
                for field in ('skill_package_sha256', 'skill_package_origin'):
                    plan[field] = receipt.get(field)
                unknown.append(f'{provider_id}:local_package_not_rehashed')
            self._compare_plans(plan, receipt, mismatches, unknown)
            self._check_installed_sources(plan, receipt, mismatches, unknown)
            state = 'update_required' if mismatches else 'unverified' if unknown else 'current'
            return {'state': state, 'update_required': bool(mismatches),
                    'reasons': sorted(set(mismatches + unknown))}
        except (OSError, ValueError, RuntimeError, KeyError, TypeError, AttributeError):
            return {'state': 'unverified', 'update_required': False,
                    'reasons': ['receipt_or_reviewed_assets_unreadable']}

    def ensure_uv(self):
        if not self.uv.resolve().is_relative_to(self.project.root):
            raise ValueError('Installer executable escapes private component data')
        if self.uv.is_file():
            if hashlib.sha256(self.uv.read_bytes()).hexdigest() != UV_SHA256:
                raise ValueError('Private uv installer was modified; existing file preserved')
            return
        print('STEP Download verified optional uv 0.12.24 from its official release', flush=True)
        archive_path = self.project.data / 'cache/uv-0.12.24.zip'
        if not archive_path.resolve().is_relative_to(self.project.data):
            raise ValueError('Installer archive escapes private cache')
        if not archive_path.is_file():
            request = urllib.request.Request(UV_URL, headers={
                'User-Agent': 'PLA-Desktop/1.0 optional-component installer',
                'Accept': 'application/octet-stream'})
            with urllib.request.urlopen(request, timeout=60) as response:
                archive = response.read(100_000_001)
            if len(archive) > 100_000_000 or hashlib.sha256(archive).hexdigest() != UV_ARCHIVE_SHA256:
                raise ValueError('Optional installer archive checksum mismatch; no code executed')
            atomic_write(archive_path, archive)
        if hashlib.sha256(archive_path.read_bytes()).hexdigest() != UV_ARCHIVE_SHA256:
            raise ValueError('Cached installer archive checksum mismatch; file preserved')
        with zipfile.ZipFile(archive_path) as archive:
            binary = archive.read('uv.exe')
        if hashlib.sha256(binary).hexdigest() != UV_SHA256:
            raise ValueError('Optional installer executable checksum mismatch')
        atomic_write(self.uv, binary)

    def run(self, command):
        print('STEP ' + command[1], flush=True)
        from desktop_runtime.installer_process_guard import run_install_command
        run_install_command(command, cwd=self.project.root, env=self.env, check=True,
                            timeout=600, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))

    def _install_skill_library(self, plan, python_spec):
        """Install at the final path under the environment+receipt transaction.

        Skill sources, caches and permissions are outside the reviewed
        environment inventory. No Windows venv is executed after relocation.
        """
        if python_spec is None:
            raise ValueError('Missing reviewed Skill Library dependency specification')
        lines = [row.strip() for row in python_spec.read_text(encoding='utf-8').splitlines()
                 if row.strip() and not row.lstrip().startswith('#')]
        if not lines or any(not re.fullmatch(
                r'[A-Za-z0-9_.-]+(?:\[[A-Za-z0-9_,.-]+\])?==[A-Za-z0-9_.+-]+', row)
                for row in lines):
            raise ValueError('Invalid reviewed Skill Library dependency specification')
        target = Path(plan['environment'])
        expected = self.project.root / '.provider_envs/skill-library'
        if target != expected or target.resolve() != expected or target.exists() or target.is_symlink():
            raise ValueError('Skill Library requires a clean final managed environment path')
        self.ensure_uv()
        target.parent.mkdir(parents=True, exist_ok=True)
        python = target / 'Scripts/python.exe'
        smoke = ('from importlib.metadata import version; '
                 'from skill_library.server import mcp; '
                 'assert version("chatgpt-skill-library") == "0.5.1"; '
                 'assert mcp.name == "Skill Library"')
        self.run([str(self.uv), 'venv', '--no-config', '--no-project',
                  '--python', PYTHON_VERSION, '--managed-python', str(target)])
        if not python.is_file():
            raise RuntimeError('Skill Library installer did not create the reviewed Python executable')
        self.run([str(self.uv), 'pip', 'install', '--no-config',
                  '--only-binary', ':all:', '--python', str(python),
                  '--index-url', 'https://pypi.org/simple', '-r', str(python_spec)])
        self.run([str(self.uv), 'pip', 'install', '--no-config',
                  '--python', str(python), '--no-deps', plan['skill_package']])
        self.run([str(python), '-I', '-c', smoke])

    def install(self, provider_id, skill_package=None, *, expected_plan=None):
        from desktop_runtime.installation_transaction import (
            InstallationTransaction, recover_transaction, reviewed_artifacts)
        plan = self.plan(provider_id, skill_package)
        if expected_plan is not None and plan != expected_plan:
            raise ValueError('Installation plan changed after review')
        groups = self.pending_environment_recovery(provider_id)
        if len(groups) > 1:
            raise RuntimeError('Overlapping installation recovery journals; supervised repair required')
        for owner in groups:
            recover_transaction(self.project.root, owner)
        self.project.stage(int(os.environ.get('PLA_BROWSER_PORT', '18931')))
        if self.plan(provider_id, skill_package) != plan:
            raise ValueError('Installation plan changed during staging')
        # Office is a single group. Standard Python/npm installs use the same
        # transaction with one provider; WPS source-only installations retain
        # their finer-grained receipt transaction from P22.
        transactional = provider_id == 'office' or (
            provider_id != 'browser' and
            any(kind == 'environment' for kind, _ in reviewed_artifacts(plan)))
        if transactional:
            with InstallationTransaction(self.project.root, plan) as transaction:
                for dependency in plan['dependencies']:
                    if self.plan(dependency['provider_id']) != dependency:
                        raise ValueError('Office dependency changed after review')
                    self._install_reviewed(dependency)
                receipt = self._install_reviewed(plan)
                if self.plan(provider_id, skill_package) != plan:
                    raise ValueError('Installation plan changed before group commit')
                for member in [*plan['dependencies'], plan]:
                    installed = self._read_receipt(member['provider_id'])
                    if installed is None or any(installed.get(k) != v for k, v in member.items()):
                        raise RuntimeError('Installation receipt does not match reviewed group plan')
                transaction.commit()
                return receipt
        return self._install_reviewed(plan)

    def _install_reviewed(self, plan):
        provider_id = plan['provider_id']
        receipt = {**plan, 'status': 'installed', 'activated': False}
        from desktop_runtime.custom_packages import get_spec_paths
        reviewed_specs = {path.name: path for path in get_spec_paths(self.project, provider_id)}
        python_spec = reviewed_specs.get(f'{provider_id}.txt')
        node_spec = reviewed_specs.get(f'{provider_id}.npm.txt')
        source_spec = reviewed_specs.get(f'{provider_id}.source.json')
        if provider_id == 'browser':
            package = self.resources / '.provider_envs/browser/node_modules/@playwright/mcp'
            if not (self.resources / 'node.exe').is_file() or not (package / 'cli.js').is_file():
                raise ValueError('Bundled browser component is missing; repair with the verified Desktop installer')
            version = json.loads((package / 'package.json').read_text())['version']
            expected = [line.strip().split('@')[-1] for line in node_spec.read_text().splitlines() if line.strip() and not line.lstrip().startswith('#')]
            if expected != [version]:
                raise ValueError('Bundled browser version does not match its reviewed specification; repair installation')
            return {'status': 'bundled_files_verified', 'provider_id': provider_id, 'version': version,
                    'activated': False, 'mcp_connection_verified': False, 'private_duplicate_not_installed': True}
        if provider_id == 'skill-library':
            self._install_skill_library(plan, python_spec)
        elif python_spec is not None:
            lines = [line.strip() for line in python_spec.read_text().splitlines() if line.strip() and not line.lstrip().startswith('#')]
            if not lines or any(not re.fullmatch(r'[A-Za-z0-9_.-]+(?:\[[A-Za-z0-9_,.-]+\])?==[A-Za-z0-9_.+-]+', line) for line in lines):
                raise ValueError('Bundled Python specifications must pin exact package versions')
            self.ensure_uv()
            environment = Path(plan['environment']).resolve()
            if not environment.is_relative_to(self.project.root):
                raise ValueError('Provider environment escapes private data')
            python = environment / 'Scripts/python.exe'
            if not python.is_file():
                self.run([str(self.uv), 'venv', '--no-config', '--no-project', '--python', PYTHON_VERSION,
                          '--managed-python', str(environment)])
            binary_only = ['--only-binary', ':all:'] if plan['source'] == 'user_custom' else []
            self.run([str(self.uv), 'pip', 'install', '--no-config', *binary_only, '--python', str(python),
                      '--index-url', 'https://pypi.org/simple', '-r', str(python_spec)])
            if plan['skill_package']:
                self.run([str(self.uv), 'pip', 'install', '--no-config', '--python', str(python),
                          '--no-deps', plan['skill_package']])
                self.run([str(python), '-I', '-c', 'from importlib.metadata import version; from skill_library.server import mcp; assert version("chatgpt-skill-library") == "0.5.1"; assert mcp.name == "Skill Library"'])
        if node_spec is not None:
            lines = [line.strip() for line in node_spec.read_text().splitlines() if line.strip() and not line.lstrip().startswith('#')]
            if not lines or any(not re.fullmatch(r'(?:@[a-z0-9_.-]+/)?[a-z0-9_.-]+@[0-9][A-Za-z0-9_.+-]*', line) for line in lines):
                raise ValueError('Bundled npm specifications must pin exact package versions')
            node = self.resources / 'node.exe'
            npm = self.resources / 'node-runtime/node_modules/npm/bin/npm-cli.js'
            if not node.is_file() or not npm.is_file():
                raise ValueError('Bundled Node/npm component is missing')
            target = self.project.root / f'.provider_envs/{provider_id}'
            if not target.resolve().is_relative_to(self.project.root):
                raise ValueError('Node environment escapes private data')
            self.run([str(node), str(npm), 'install', '--prefix', str(target), '--ignore-scripts',
                      '--no-audit', '--no-fund', '--registry=https://registry.npmjs.org', *lines])
        if source_spec is not None:
            # Use the reviewed Node/npm pair bundled with Desktop. A host npm.cmd
            # may fail under the frozen app's PATH or resolve a mismatched Node.
            # Git remains an explicit system prerequisite, not installed silently.
            from provider.source_provider_setup import setup_git_npm_source
            node = self.resources / 'node.exe'
            npm_cli = self.resources / 'node-runtime/node_modules/npm/bin/npm-cli.js'
            if not node.is_file() or not npm_cli.is_file():
                raise ValueError('Bundled Node/npm CLI is missing; repair the Desktop installer')
            def receipt_payload(result):
                if result.get('source_integrity') is not None:
                    receipt['source_integrity'] = result['source_integrity']
                return json.dumps(receipt, indent=2).encode()

            prior = os.environ.copy()
            try:
                os.environ.clear(); os.environ.update(self.env)
                setup_git_npm_source(
                    self.project.root, provider_id, source_spec,
                    timeout_seconds=600, managed_node=node, managed_npm_cli=npm_cli,
                    expected_patches=plan['patch_hashes'],
                    receipt_factory=receipt_payload, receipt_writer=atomic_write)
            finally:
                os.environ.clear(); os.environ.update(prior)
            return receipt
        atomic_write(self.project.root / f'receipts/{provider_id}.json', json.dumps(receipt, indent=2).encode())
        return receipt


CORE_BUNDLE_IDS = (
    'computer', 'markitdown', 'office',
    'pdf', 'software-migration', 'windows-management',
)


def installation_conflict_ids(provider_id):
    """An Office child backend must not be replaced while its parent is active."""
    selected = set(CORE_BUNDLE_IDS if provider_id == 'starter-pack' else (provider_id,))
    office_family = {'office', 'office-enhancement', 'wps-office'}
    if selected & office_family:
        selected.update(office_family)
    return selected


def core_bundle_plan(installer):
    """One reviewed installation plan for the official optional starter set."""
    plans = [installer.plan(provider_id) for provider_id in CORE_BUNDLE_IDS]
    if any(row['source'] != 'bundled' for row in plans):
        raise ValueError('Starter pack must contain only bundled reviewed specifications')
    return {'bundle': 'starter-pack', 'providers': list(CORE_BUNDLE_IDS), 'plans': plans,
            'activated': False, 'requires_explicit_enable': True}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--resources', type=Path, required=True)
    parser.add_argument('--provider-id')
    parser.add_argument('--bundle', action='store_true')
    parser.add_argument('--skill-package')
    parser.add_argument('--expected-plan-sha256')
    parser.add_argument('--installer-handoff')
    args = parser.parse_args()
    if args.bundle == bool(args.provider_id) or (args.bundle and args.skill_package):
        parser.error('Select one provider ID or the reviewed starter bundle')
    from desktop_runtime.component_lock import component_worker
    from desktop_runtime.installer_process_guard import installer_process_lifetime
    with component_worker(args.data_dir, args.installer_handoff), installer_process_lifetime(args.data_dir):
        installer = ComponentInstaller(args.data_dir, args.resources)
        plan = core_bundle_plan(installer) if args.bundle else installer.plan(args.provider_id, args.skill_package)
        if args.expected_plan_sha256 and hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest() != args.expected_plan_sha256:
            raise ValueError('Installation plan or package changed after review')
        from desktop_runtime.installation_transaction import cleanup_completed_workspaces
        removed = cleanup_completed_workspaces(installer.project.root)
        if removed:
            print(f'STEP Cleaned {removed} finalized installation workspaces', flush=True)
        if args.bundle:
            for item in plan['plans']:
                provider_id = item['provider_id']
                print('BUNDLE ' + provider_id, flush=True)
                installer.install(provider_id, expected_plan=item)
            print(json.dumps({'bundle': 'starter-pack', 'status': 'installed', 'providers': CORE_BUNDLE_IDS,
                              'activated': False, 'requires_explicit_enable': True}), flush=True)
        else:
            print(json.dumps(installer.install(args.provider_id, args.skill_package, expected_plan=plan)), flush=True)
