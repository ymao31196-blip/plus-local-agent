"""Read-only verification of a staged or installed PLA mode UI delivery."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from desktop_runtime.mode_engine import ModeEngineProcess


def verify(resource: Path, expected: Path, check_shared_source: bool = False, source_only: bool = False):
    resource, expected = resource.resolve(), expected.resolve()
    filename = 'PLA_COS_BACKEND_STAGE.json'
    actual_bytes = (resource / filename).read_bytes()
    expected_bytes = (expected / filename).read_bytes()
    if actual_bytes != expected_bytes:
        raise ValueError('Installed metadata does not match the verified delivery candidate')
    metadata = json.loads(actual_bytes.decode('utf-8'))
    if metadata.get('ui_revision') not in {'pla-ui-2', 'pla-ui-3', 'pla-ui-4', 'pla-ui-5'}:
        raise ValueError('Not a supported PLA UI delivery')
    if metadata.get('ui_revision') == 'pla-ui-5':
        # R5 deliberately pairs a changed engine with a changed extension.
        # Do not accept an R4 manifest with only its revision label changed.
        required = {'app/engine.cjs', 'extension/background.js', 'extension/content.js',
                    'extension/mode_view.js', 'extension/panel.css', 'extension/panel.html',
                    'extension/pla-mode-settings.js', 'extension/pla-view.js', 'extension/usage.js'}
        if metadata.get('r5_pair_protocol') == 16:
            required |= {'extension/manifest.json', 'extension/pla-monitor.js', 'extension/pla-finish-evidence.js'}
            if not metadata.get('r5_finish_parser_sha256'):
                raise ValueError('Missing R5 Finish parser lineage')
            if metadata.get('r5_finish_receipt_gate') == 1:
                required.add('extension/pairing_adapter.js')
                parent = metadata.get('r5_guard_parent_manifest_sha256', '')
                if len(parent) != 64 or any(c not in '0123456789abcdef' for c in parent):
                    raise ValueError('Missing R5 guard parent lineage')
        receipt=metadata.get('r5_tool_receipt_display')
        if receipt is not None:
            if receipt!=1 or metadata.get('r5_pair_protocol')!=16 or metadata.get('r5_finish_receipt_gate')!=1:
                raise ValueError('Invalid R5 tool receipt overlay')
            required.add('extension/fiber.js')
            if metadata.get('r5_tool_receipt_parent_manifest_sha256')!='0f78ef8f9d376f13b2d0f519476557684e1a8c507c9e1bb5f2008f5cbf993802':
                raise ValueError('Invalid R5 tool receipt parent pin')
            receipt_source=metadata.get('r5_tool_receipt_source_sha256',{})
            receipt_names={'pla_tool_receipt_evidence_r5.js','pla_tool_receipt_state_r5.js',
                           'pla_tool_receipt_clock_r5.js','pla_tool_receipt_restore_r5.js',
                           'stage_tool_receipt_r5.py','test_tool_receipt_r5.cjs',
                           'test_tool_receipt_clock_r5.cjs','test_mode_status_r5.cjs'}
            if set(receipt_source)!=receipt_names or any(not isinstance(x,str) or len(x)!=64 or any(c not in '0123456789abcdef' for c in x) for x in receipt_source.values()):
                raise ValueError('Incomplete R5 tool receipt source inventory')
            if check_shared_source:
                for name,digest in receipt_source.items():
                    source=ROOT/'browser_extension'/'cos_mode'/name
                    if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest()!=digest:
                        raise ValueError('R5 tool receipt source drift: '+name)
        repair = metadata.get('r5_tool_receipt_repair')
        if repair is not None:
            if (repair != 2 or receipt != 1 or metadata.get('r5_human_pause') != 2 or
                    metadata.get('r5_pair_protocol') != 16 or metadata.get('r5_finish_receipt_gate') != 1 or
                    metadata.get('r5_tool_receipt_repair_parent_manifest_sha256') != '61e0d23fb48adee7a182e5290fe73ce385d53bff82fa236848bb3ae10f65864f' or
                    metadata.get('r5_tool_receipt_repair_parent_fiber_sha256') != 'f4c6602217d30ddb08ed5c7e6a778340c65ec213dfc06259622ff28ec847be9a'):
                raise ValueError('Invalid R5 receipt repair lineage')
            repair_sources = metadata.get('r5_tool_receipt_repair_sources_sha256', {})
            names = {'stage_tool_receipt_repair_r5.py', 'pla_tool_receipt_evidence_r5_v2.js',
                     'test_tool_receipt_repair_r5.cjs'}
            if set(repair_sources) != names:
                raise ValueError('Incomplete R5 receipt repair sources')
            for name, digest in repair_sources.items():
                if not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
                    raise ValueError('Invalid R5 receipt repair source digest')
                if check_shared_source:
                    source = ROOT/'browser_extension'/'cos_mode'/name
                    if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != digest:
                        raise ValueError('R5 receipt repair source drift: '+name)
        display_ownership = metadata.get('r5_display_ownership')
        if display_ownership is not None:
            if (display_ownership != 1 or repair != 2 or
                    metadata.get('r5_display_ownership_parent_manifest_sha256') != '385c9b669a4314bf786de4478b351bb4f69741850281e19774fc682a9df1bb62' or
                    set(metadata.get('r5_display_ownership_changed_files', [])) != {
                        'extension/content.js', 'extension/overlay.css', 'extension/pla-view.js'}):
                raise ValueError('Invalid R5 display-ownership overlay lineage')
            display_sources = metadata.get('r5_display_ownership_sources_sha256', {})
            names = {'stage_display_ownership_r5.py', 'test_display_ownership_r5.cjs',
                     'verify_mode_ui_delivery.py'}
            if set(display_sources) != names:
                raise ValueError('Incomplete R5 display-ownership source inventory')
            for name, digest in display_sources.items():
                if not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
                    raise ValueError('Invalid R5 display-ownership source digest: '+name)
                if check_shared_source:
                    source = ROOT/'browser_extension'/'cos_mode'/name
                    if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != digest:
                        raise ValueError('R5 display-ownership source drift: '+name)
        human_pause = metadata.get('r5_human_pause')
        if human_pause is not None:
            if (human_pause not in (1, 2) or receipt != 1 or metadata.get('r5_pair_protocol') != 16 or
                    metadata.get('r5_finish_state_version') != 1 or metadata.get('r5_finish_receipt_gate') != 1 or
                    metadata.get('r5_human_pause_parent_manifest_sha256') != '0f99abc64f8244196016261f961b7f5b63d62a1057ea41bd90f58e7002ad514f' or
                    metadata.get('r5_human_pause_engine_parent_sha256') != 'd9fe1b6425f2a7dd267a512e4c2bc3e99036d2bbf3da7d9d9cb8a0de576c51a4'):
                raise ValueError('Invalid R5 human-pause pair lineage')
            sources = {'stage_goal_human_pause_r5.py': metadata.get('r5_human_pause_overlay_sha256')}
            if human_pause == 2:
                if metadata.get('r5_human_pause_delivery_parent_manifest_sha256') != '3d24356a3b8f188c8573ecb1db5f82a0a443af8d8e7b017769cf2a487215ed2a':
                    raise ValueError('Invalid reviewed human-pause v1 parent pin')
                sources = metadata.get('r5_human_pause_delivery_sources_sha256', {})
                if (set(sources) != {'stage_goal_human_pause_r5.py', 'stage_goal_human_pause_delivery_r5.py', 'test_goal_human_pause_r5.py'} or
                        sources.get('stage_goal_human_pause_r5.py') != metadata.get('r5_human_pause_overlay_sha256')):
                    raise ValueError('Incomplete R5 human-pause delivery source inventory')
            for name, digest in sources.items():
                if not isinstance(digest, str) or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
                    raise ValueError('Invalid R5 human-pause source digest: '+name)
                if check_shared_source:
                    source = ROOT/'browser_extension'/'cos_mode'/name
                    if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != digest:
                        raise ValueError('R5 human-pause source drift: '+name)
        if set(metadata.get('r5_changed_files', [])) != required or not metadata.get('r5_source_sha256'):
            raise ValueError('Incomplete paired R5 delivery manifest')
        if check_shared_source:
            snapshot = metadata.get('r5_shared_view_source_sha256', {})
            names = {'content.js','background.js','window_workflow.js','manifest.json','session_identity.js','dom_adapter.js','pairing_adapter.js','panel.html','panel.css','panel.js'}
            if set(snapshot) != names:
                raise ValueError('Missing exact shared extension source snapshot')
            extension = ROOT / 'browser_extension/extension'
            drift = [name for name,digest in snapshot.items() if not (extension/name).is_file() or hashlib.sha256((extension/name).read_bytes()).hexdigest()!=digest]
            if drift:
                raise ValueError('Shared source drift requires integration review: '+', '.join(drift))
            if metadata.get('r5_pair_protocol') == 16:
                parser = extension / 'judge_protocol.js'
                if not parser.is_file() or hashlib.sha256(parser.read_bytes()).hexdigest() != metadata['r5_finish_parser_sha256']:
                    raise ValueError('Shared Finish evidence parser drift requires integration review')
    if source_only:
        if not check_shared_source or metadata.get('ui_revision') != 'pla-ui-5':
            raise ValueError('Source-only preflight requires the R5 shared-source check')
        return {'resource': str(resource), 'ui_revision': metadata['ui_revision'],
                'metadata_sha256': hashlib.sha256(actual_bytes).hexdigest(),
                'pair_protocol': metadata.get('r5_pair_protocol'),
                'finish_state_version': metadata.get('r5_finish_state_version'),
                'finish_receipt_gate': metadata.get('r5_finish_receipt_gate'),
                'human_pause': metadata.get('r5_human_pause'),
                'tool_receipt_display': metadata.get('r5_tool_receipt_display'),
                'resource_inventory_rechecked': False, 'status': 'SOURCE_PREFLIGHT_PASS'}
    # _verify is the production verifier: complete inventory, exact hashes,
    # pinned engine identity and portable resources. It starts no processes.
    with tempfile.TemporaryDirectory(prefix='pla-ui-verify-') as temp:
        ModeEngineProcess(resource, Path(temp) / 'data', require_portable=True)._verify()
    return {'resource': str(resource), 'ui_revision': metadata['ui_revision'],
            'upstream_commit': metadata['upstream_commit'],
            'files_verified': len(metadata['packaged_files_sha256']),
            'metadata_sha256': hashlib.sha256(actual_bytes).hexdigest(), 'status': 'PASS'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--resource', required=True, type=Path)
    parser.add_argument('--expected', type=Path, default=ROOT / 'browser_extension/build/cos-mode-portable-stage-8-ui-r2')
    parser.add_argument('--check-shared-source', action='store_true', help='Before unified R5 build, refuse changed shared extension inputs')
    parser.add_argument('--source-only', action='store_true', help='Preflight already verified candidate lineage only; never used for staging or the actual build')
    args = parser.parse_args()
    print(json.dumps(verify(args.resource, args.expected, args.check_shared_source, args.source_only), ensure_ascii=False, indent=2))
