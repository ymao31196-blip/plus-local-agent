"""Offline regression checks for reviewed WPS Windows Excel readback compatibility."""
from pathlib import Path
import json
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "provider_patches/wps-office/windows-excel-readback.patch"
ACTIONS = (
    "getCellValue", "getRangeData", "getFormula", "getCellInfo",
    "getSheetList", "getSelection",
)


def _postimage():
    text = PATCH.read_text(encoding="utf-8")
    return "\n".join(
        line[1:] for line in text.splitlines()
        if line.startswith((" ", "+")) and not line.startswith("+++ ")
    )


def _helper_and_actions():
    post = _postimage()
    helper = re.search(r"(?ms)^function Get-TargetExcelSheet.*?^\}", post)
    assert helper is not None
    actions = []
    for name in ACTIONS:
        match = re.search(r'(?ms)^    "' + name + r'" \{\n.*?^    \}', post)
        assert match is not None, name
        actions.append(match.group())
    return helper.group(), "\n".join(actions)


def test_readback_patch_contains_complete_guarded_actions():
    helper, actions = _helper_and_actions()
    assert "throw" in helper
    assert "Get-TargetExcelSheet $excel $p" in actions
    assert actions.count('$ErrorActionPreference = "Stop"') == len(ACTIONS)
    assert actions.count("success = $false; error = $_.Exception.Message") == len(ACTIONS)
    assert "index = ($i - 1)" in actions
    assert "active = ($sheet.Name -eq $activeName)" in actions
    assert "sheet = $sheet; rowCount = $rows; columnCount = $columns" in actions


def test_patch_applies_to_existing_reviewed_checkout():
    """Check only; do not alter the shared provider checkout."""
    source = ROOT / ".provider_sources/wps-office"
    git = shutil.which("git")
    if not git or not (source / ".git").exists():
        pytest.skip("reviewed provider checkout not present")
    command = [git, "-C", str(source), "apply", "--check"]
    check = subprocess.run(command + [str(PATCH)], capture_output=True, text=True, timeout=20)
    if check.returncode:
        reverse = subprocess.run(command + ["--reverse", str(PATCH)], capture_output=True, text=True, timeout=20)
        assert reverse.returncode == 0, check.stderr


MOCK = r'''
param([string]$Action, [string]$Params = "{}")
$p = ConvertFrom-Json $Params
$ErrorActionPreference = "Stop"
function Make-Sheet($name, $value, $formula) {
    $cell = [pscustomobject]@{
        Count = 1; Value2 = $value; Text = [string]$value
        Formula = $formula; FormulaLocal = $formula; NumberFormat = "General"
        Font = @{ Name = "Mock"; Size = 11; Bold = $false }
        Interior = @{ Color = 16777215 }
        Rows = @{ Count = 1 }; Columns = @{ Count = 1 }
    }
    $cell | Add-Member ScriptMethod Address { return '$B$2' }
    $cells = [pscustomobject]@{ Cell = $cell }
    $cells | Add-Member ScriptMethod Item { param($row,$col); return $this.Cell }
    $cell | Add-Member NoteProperty Cells $cells
    $sheet = [pscustomobject]@{ Name = $name; Visible = -1; Cell = $cell; Cells = $cells }
    $sheet | Add-Member ScriptMethod Range { param($address); return $this.Cell }
    return $sheet
}
$first = Make-Sheet "First" 11 "=1+10"
$second = Make-Sheet "Second" 42 "=6*7"
$sheets = [pscustomobject]@{ Items = @($first,$second); Count = 2 }
$sheets | Add-Member ScriptMethod Item {
    param($key)
    if ($key -is [int]) { return $this.Items[$key - 1] }
    foreach ($item in $this.Items) {
        if ($item.Name -eq $key) { return $item }
    }
    return $null
}
$script:fakeExcel = [pscustomobject]@{
    ActiveWorkbook = [pscustomobject]@{ Sheets = $sheets }
    ActiveSheet = $first; Selection = $first.Cell
}
function Get-WpsExcel { return $script:fakeExcel }
function Output-Json($value) { ConvertTo-Json -InputObject $value -Depth 8 -Compress }
'''


@pytest.fixture
def mocked_bridge(tmp_path):
    ps = shutil.which("powershell.exe") or shutil.which("pwsh")
    if not ps:
        pytest.skip("PowerShell unavailable")
    helper, actions = _helper_and_actions()
    script = tmp_path / "mock-bridge.ps1"
    script.write_text(MOCK + "\n" + helper + "\nswitch ($Action) {\n" + actions + "\n}\n",
                      encoding="utf-8-sig")
    def invoke(action, arguments):
        result = subprocess.run(
            [ps, "-NoProfile", "-NonInteractive", "-File", str(script),
             "-Action", action, "-Params", json.dumps(arguments, separators=(",", ":"))],
            text=True, capture_output=True, timeout=20,
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)
    return invoke


@pytest.mark.parametrize("action,args,field,value", [
    ("getCellValue", {"sheet": "Second", "row": 2, "col": 2}, "value", 42),
    ("getFormula", {"sheet": "Second", "cell": "B2"}, "formula", "=6*7"),
    ("getCellInfo", {"sheet": "Second", "cell": "B2"}, "value", 42),
    ("getRangeData", {"sheet": "Second", "range": "B2"}, "data", [[42]]),
])
def test_readback_uses_requested_sheet(mocked_bridge, action, args, field, value):
    result = mocked_bridge(action, args)
    assert result["success"] is True, result
    assert result["data"][field] == value


@pytest.mark.parametrize("action,args", [
    ("getCellValue", {"sheet": "Missing", "row": 1, "col": 1}),
    ("getFormula", {"sheet": "Missing", "cell": "A1"}),
    ("getCellInfo", {"sheet": "Missing", "cell": "A1"}),
    ("getRangeData", {"sheet": "Missing", "range": "A1"}),
    ("getCellValue", {"sheet": "First", "row": 0, "col": 1}),
    ("getCellValue", {"sheet": "First", "row": 1.5, "col": 1}),
])
def test_invalid_read_target_is_explicit_failure(mocked_bridge, action, args):
    result = mocked_bridge(action, args)
    assert result["success"] is False
    assert result["error"]


def test_sheet_list_matches_typescript_display_contract(mocked_bridge):
    result = mocked_bridge("getSheetList", {})
    assert result["success"] is True
    assert result["data"]["count"] == 2
    assert [(s["name"], s["index"], s["active"]) for s in result["data"]["sheets"]] == [
        ("First", 0, True), ("Second", 1, False)
    ]


def test_selection_matches_typescript_display_contract(mocked_bridge):
    result = mocked_bridge("getSelection", {})
    assert result["success"] is True
    data = result["data"]
    assert (data["sheet"], data["address"], data["rowCount"], data["columnCount"]) == (
        "First", "$B$2", 1, 1
    )
    assert (data["rows"], data["columns"]) == (1, 1)
