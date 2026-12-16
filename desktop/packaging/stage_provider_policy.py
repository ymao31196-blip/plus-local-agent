"""Stage the minimal reviewed policy import closure for isolated providers."""
from pathlib import Path
import argparse
import shutil


POLICY_FILES = (
    "host/__init__.py",
    "host/workspace_manager.py",
    "runtime/__init__.py",
    "runtime/runtime_context.py",
)


def stage_policy(project: Path, resources: Path):
    dest = resources / "provider-assets" / "policy"
    for relative in POLICY_FILES:
        source = project / "src" / relative
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--project-root", required=True, type=Path)
    parser.add_argument("--resources", required=True, type=Path)
    args = parser.parse_args()
    stage_policy(args.project_root, args.resources)
