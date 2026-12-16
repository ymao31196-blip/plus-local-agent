from __future__ import annotations

import argparse
import re
from pathlib import Path


_HOOK_INCLUDE = re.compile(
    r'^\s*!include\s+"([^"]*installer-hooks\.nsh)"\s*$', re.IGNORECASE
)
_POSTINSTALL_CALL = re.compile(
    r'^\s*!insertmacro\s+NSIS_HOOK_POSTINSTALL\s*$', re.IGNORECASE
)
_POSTINSTALL_START = re.compile(
    r'^\s*!macro\s+NSIS_HOOK_POSTINSTALL\s*$', re.IGNORECASE
)
_MACRO_END = re.compile(r'^\s*!macroend\s*$', re.IGNORECASE)
_LEGACY_CLEANUP = re.compile(
    r'^\s*RMDir\s+/r\s+"\$INSTDIR\\resources\\mode-engine\\extension"\s*$',
    re.IGNORECASE,
)
_FORBIDDEN_PAYLOAD = re.compile(
    r"mode-engine[\\/]+extension[\\/]+|browser_extension[\\/]+|"
    r"pla-browser-host\.exe|native-host\.json|host-config\.json",
    re.IGNORECASE,
)


def verify_desktop_only_nsis(text: str, nsis_path: Path) -> None:
    lines = text.splitlines()
    includes = [match.group(1) for line in lines if (match := _HOOK_INCLUDE.fullmatch(line))]
    if len(includes) != 1:
        raise ValueError("Generated NSIS must include exactly one installer-hooks.nsh file.")

    hook_path = Path(includes[0])
    if not hook_path.is_absolute():
        hook_path = nsis_path.parent / hook_path
    try:
        hook_lines = hook_path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError) as exc:
        raise ValueError(f"Cannot read generated NSIS hook include: {hook_path}: {exc}") from exc

    starts = [i for i, line in enumerate(hook_lines) if _POSTINSTALL_START.fullmatch(line)]
    if len(starts) != 1:
        raise ValueError("Installer hook must define NSIS_HOOK_POSTINSTALL exactly once.")
    end = next((i for i in range(starts[0] + 1, len(hook_lines))
                if _MACRO_END.fullmatch(hook_lines[i])), None)
    if end is None:
        raise ValueError("Installer hook NSIS_HOOK_POSTINSTALL macro is not terminated.")

    cleanup = [line for line in hook_lines[starts[0] + 1:end]
               if _LEGACY_CLEANUP.fullmatch(line)]
    if len(cleanup) != 1:
        raise ValueError(
            "NSIS_HOOK_POSTINSTALL must contain exactly one cleanup for "
            'the obsolete "$INSTDIR\\resources\\mode-engine\\extension" directory.'
        )

    calls = [line for line in lines if _POSTINSTALL_CALL.fullmatch(line)]
    if len(calls) != 1:
        raise ValueError("Generated NSIS must invoke NSIS_HOOK_POSTINSTALL exactly once.")

    forbidden_script = [
        line for line in lines
        if not _HOOK_INCLUDE.fullmatch(line) and _FORBIDDEN_PAYLOAD.search(line)
    ]
    forbidden_hook = [
        line for line in hook_lines
        if not _LEGACY_CLEANUP.fullmatch(line) and _FORBIDDEN_PAYLOAD.search(line)
    ]
    if forbidden_script or forbidden_hook:
        offenders = (forbidden_script + forbidden_hook)[:5]
        raise ValueError(
            "Generated NSIS or its installer hook contains a forbidden browser payload reference: "
            + " | ".join(line.strip() for line in offenders)
        )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("nsis", type=Path)
    args = parser.parse_args()
    try:
        verify_desktop_only_nsis(
            args.nsis.read_text(encoding="utf-8-sig"), args.nsis.resolve()
        )
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"Desktop-only NSIS verification failed: {exc}")
        return 1
    print("Desktop-only NSIS verified: post-install legacy cleanup present; no browser payload bundled.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
