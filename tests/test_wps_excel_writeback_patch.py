"""Offline WPS Excel writeback regressions; no live workbook mutations."""
from pathlib import Path
import json
import re
import shutil
import subprocess

import pytest
from test_wps_excel_readback_patch import _helper_and_actions

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "provider_patches/wps-office/windows-excel-writeback.patch"
READBACK = PATCH.with_name("windows-excel-readback.patch")
ACTIONS = (
    "setCellValue", "setRangeData", "setFormula", "setCellFormat",
    "setNumberFormat", "setColumnWidth", "setRowHeight", "mergeCells",
    "unmergeCells", "switchSheet", "createSheet", "freezePanes",
)


def _actions():
    post = "\n".join(
        line[1:] for line in PATCH.read_text(encoding="utf-8").splitlines()
        if line.startswith((" ", "+")) and not line.startswith("+++ ")
    )
    out = []
    for name in ACTIONS:
        match = re.search(r'(?ms)^    "' + name + r'" \{\n.*?^    \}', post)
        assert match, name
        out.append(match.group())
    return "\n".join(out)


def test_all_write_actions_guard_com_errors():
    actions = _actions()
    assert actions.count('$ErrorActionPreference = "Stop"') == len(ACTIONS)
    assert actions.count("success = $false; error = $_.Exception.Message") == len(ACTIONS)


def test_patch_applies_after_readback_without_mutating_checkout(tmp_path):
    source = ROOT / ".provider_sources/wps-office/wps-office-mcp/scripts/wps-com.ps1"
    git = shutil.which("git")
    if not source.exists() or not git:
        pytest.skip("reviewed checkout or git unavailable")
    target = tmp_path / "wps-office-mcp/scripts/wps-com.ps1"
    target.parent.mkdir(parents=True)
    shutil.copyfile(source, target)
    def run(*args):
        result = subprocess.run([git, "apply", *map(str, args)], cwd=tmp_path,
                                capture_output=True, text=True, timeout=20)
        assert result.returncode == 0, result.stderr
    image = target.read_text(encoding="utf-8")
    if "function Get-TargetExcelSheet" not in image:
        run(READBACK)
    if 'Worksheet activation did not change the active sheet' in image:
        run("--check", "--reverse", PATCH)
    else:
        run("--check", PATCH)
        run(PATCH)
        assert 'Worksheet activation did not change the active sheet' in target.read_text(encoding="utf-8")


MOCK = r'''
param([string]$Action, [string]$Params = "{}")
$p = ConvertFrom-Json $Params
function Make-Sheet($name, $value, $index=1) {
    $cell = [pscustomobject]@{
        Count=1; Row=2; Column=2; Value2=$value; Formula="=1+1"
        NumberFormat="General"; ColumnWidth=8; RowHeight=15; Merged=$false
        Rows=@{Count=1}; Columns=@{Count=1}
        Font=@{ Bold=$false; Italic=$false; Size=11; Color=0; Name="Mock"; Underline=-4142; Strikethrough=$false }
        Interior=@{Color=0}; HorizontalAlignment=0; VerticalAlignment=0; WrapText=$false
    }
    $cells = [pscustomobject]@{ Cell=$cell }
    $cells | Add-Member ScriptMethod Item {
        param($row,$col)
        if ($row -gt 1048576 -or $col -gt 16384) { throw "Cell out of range" }
        return $this.Cell
    }
    $cell | Add-Member NoteProperty Cells $cells
    $cell | Add-Member ScriptMethod Merge { param($across); $this.Merged=$true; return $true }
    $cell | Add-Member ScriptMethod UnMerge { $this.Merged=$false; return $true }
    $cell | Add-Member ScriptMethod Select { return $true }
    $sheet=[pscustomobject]@{
        Name=$name; Index=$index; Cell=$cell; Cells=$cells; LastRange=""
        Rows=@{Count=1048576}; Columns=@{Count=16384}
    }
    $sheet | Add-Member ScriptMethod Range {
        param($address)
        if ($address -eq "INVALID") { throw "Invalid range" }
        $this.LastRange=$address
        return $this.Cell
    }
    $sheet | Add-Member ScriptMethod Activate { $script:fakeExcel.ActiveSheet=$this; return $true }
    return $sheet
}
$first=Make-Sheet "First" 11 1
$second=Make-Sheet "Second" 42 2
$first.Cell.Merged=$true
$second.Cell.Merged=$true
$sheets=[pscustomobject]@{Items=@($first,$second); Count=2}
$sheets | Add-Member ScriptMethod Item {
    param($key)
    if ($key -is [int]) { return $this.Items[$key-1] }
    foreach ($item in $this.Items) { if ($item.Name -eq $key) { return $item } }
    # Real COM can report nonterminating errors; test the Stop guard.
    Write-Error "Worksheet not found"
    return $null
}
$sheets | Add-Member ScriptMethod Add {
    param($before,$after)
    $new=Make-Sheet "Temporary" 0
    $position=0
    if ($after -and $after -isnot [System.Reflection.Missing]) { $position=$after.Index }
    elseif ($before -and $before -isnot [System.Reflection.Missing]) { $position=$before.Index-1 }
    $updated=@()
    for ($i=0;$i -le $this.Count;$i++) {
        if ($i -eq $position) { $updated+=,$new }
        if ($i -lt $this.Count) { $updated+=,$this.Items[$i] }
    }
    $this.Items=$updated
    $this.Count=$updated.Count
    for ($i=0;$i -lt $updated.Count;$i++) { $updated[$i].Index=$i+1 }
    $script:fakeExcel.ActiveSheet=$new
    return $new
}
$script:fakeExcel=[pscustomobject]@{
    ActiveWorkbook=[pscustomobject]@{Sheets=$sheets}; ActiveSheet=$first
    ActiveWindow=[pscustomobject]@{FreezePanes=$true}
}
function Get-WpsExcel { return $script:fakeExcel }
function Convert-HexColorToRgbInt($color) {
    if ($color -notmatch '^#[0-9a-fA-F]{6}$') { return $null }
    return 16777215
}
function Convert-ColumnNumberToLetter($number) {
    $letters=""
    while ($number -gt 0) {
        $number--
        $letters=[char](65+($number%26))+$letters
        $number=[math]::Floor($number/26)
    }
    return $letters
}
function Snapshot($sheet) {
    $c=$sheet.Cell
    return @{value=$c.Value2; formula=$c.Formula; bold=$c.Font.Bold; size=$c.Font.Size
        numberFormat=$c.NumberFormat; width=$c.ColumnWidth; height=$c.RowHeight
        merged=$c.Merged; lastRange=$sheet.LastRange}
}
function Output-Json($value) {
    ConvertTo-Json -Compress -Depth 12 -InputObject @{
        response=$value; first=(Snapshot $first); second=(Snapshot $second)
        active=$script:fakeExcel.ActiveSheet.Name; frozen=$script:fakeExcel.ActiveWindow.FreezePanes
        names=@($sheets.Items | ForEach-Object {$_.Name})
    }
}
'''


@pytest.fixture
def invoke(tmp_path):
    ps = shutil.which("powershell.exe") or shutil.which("pwsh")
    if not ps:
        pytest.skip("PowerShell unavailable")
    helper, _ = _helper_and_actions()
    script = tmp_path / "mock-writeback.ps1"
    script.write_text(MOCK + "\n" + helper + "\nswitch ($Action) {\n" + _actions() + "\n}\n",
                      encoding="utf-8-sig")
    def call(action, args):
        result = subprocess.run(
            [ps, "-NoProfile", "-NonInteractive", "-File", str(script),
             "-Action", action, "-Params", json.dumps(args, separators=(",", ":"))],
            capture_output=True, text=True, timeout=20,
        )
        assert result.returncode == 0, result.stderr
        assert not result.stderr, result.stderr
        return json.loads(result.stdout)
    return call


TARGET_CASES = [
    ("setCellValue", {"row":2,"col":2,"value":"marker"}, "value", "marker"),
    ("setRangeData", {"range":"B2","data":[["a","b"],["c","d"]]}, "value", "d"),
    ("setFormula", {"range":"B2","formula":"=6*7"}, "formula", "=6*7"),
    ("setCellFormat", {"range":"B2","format":{"bold":True,"fontSize":16}}, "bold", True),
    ("setNumberFormat", {"range":"B2","format":"0.000"}, "numberFormat", "0.000"),
    ("setColumnWidth", {"column":"B:C","width":19}, "width", 19),
    ("setRowHeight", {"row":5,"height":30}, "height", 30),
    ("unmergeCells", {"range":"F2:G2"}, "merged", False),
]


@pytest.mark.parametrize("action,args,field,expected", TARGET_CASES)
def test_explicit_target_only(invoke, action, args, field, expected):
    result = invoke(action, dict(args, sheet="Second"))
    assert result["response"]["success"] is True, result
    assert result["first"]["lastRange"] == ""
    assert result["first"]["value"] == 11
    assert result["second"][field] == expected
    assert result["active"] == "First"
    if action == "setColumnWidth":
        assert result["second"]["lastRange"] == "B:C"
    if action == "setFormula":
        assert result["response"]["data"]["value"] == 42
    if action == "setRangeData":
        assert result["response"]["data"]["cellsWritten"] == 4


@pytest.mark.parametrize("action,args", [(a,b) for a,b,_,_ in TARGET_CASES] + [
    ("mergeCells", {"range":"F2:G2"}),
    ("switchSheet", {"name":"Missing"}),
])
def test_missing_sheet_is_failure(invoke, action, args):
    result = invoke(action, dict(args, sheet="Missing"))
    assert result["response"]["success"] is False, result
    assert result["first"]["value"] == 11
    assert result["second"]["value"] == 42
    assert result["first"]["lastRange"] == result["second"]["lastRange"] == ""
    assert result["active"] == "First"


def test_merge_is_targeted_and_emits_only_json(invoke):
    result = invoke("mergeCells", {"sheet":"Second","range":"F2:G2"})
    assert result["response"]["success"] is True
    assert result["second"]["lastRange"] == "F2:G2"
    assert result["first"]["lastRange"] == ""


@pytest.mark.parametrize("action,args", [
    ("setCellValue", {"row":0,"col":2,"value":"x"}),
    ("setCellValue", {"row":1.5,"col":2,"value":"x"}),
    ("setRangeData", {"range":"B2","data":[["a"],["b","c"]]}),
    ("setRangeData", {"range":"B2","data":[]}),
    ("setFormula", {"range":"B2","formula":"not formula"}),
    ("setCellFormat", {"range":"B2","format":{"bold":True,"bgColor":"invalid"}}),
    ("setColumnWidth", {"column":"B:C:D","width":19}),
    ("setRowHeight", {"row":5,"height":-1}),
    ("mergeCells", {"range":"INVALID"}),
])
def test_invalid_inputs_fail_before_mutation(invoke, action, args):
    result = invoke(action, dict(args, sheet="Second"))
    assert result["response"]["success"] is False, result
    assert result["second"]["value"] == 42
    assert result["second"]["bold"] is False


def test_switch_sheet_contract(invoke):
    result = invoke("switchSheet", {"name":"Second"})
    assert result["response"]["data"]["activatedSheet"] == "Second"
    assert result["active"] == "Second"


@pytest.mark.parametrize("args,expected,index", [
    ({"name":"New"}, ["First","Second","New"], 2),
    ({"name":"New","position":2}, ["First","Second","New"], 2),
    ({"name":"New","position":0}, ["New","First","Second"], 0),
    ({"name":"New","position":1}, ["First","New","Second"], 1),
])
def test_create_sheet_position_and_contract(invoke, args, expected, index):
    result = invoke("createSheet", args)
    assert result["response"]["success"] is True, result
    assert result["names"] == expected
    assert result["response"]["data"]["name"] == "New"
    assert result["response"]["data"]["index"] == index


@pytest.mark.parametrize("args", [
    {"name":"First"}, {"name":"Bad/Name"}, {"name":"New","position":3},
    {"name":"New","position":0.5},
])
def test_invalid_create_does_not_add_sheet(invoke, args):
    result = invoke("createSheet", args)
    assert result["response"]["success"] is False, result
    assert result["names"] == ["First","Second"]


@pytest.mark.parametrize("args,frozen,selection", [
    ({"freeze":True,"row":2,"column":2}, True, "B2"),
    ({"freeze":True,"row":3}, True, "A3"),
    ({"freeze":True,"column":3}, True, "C1"),
    ({"freeze":False,"row":2,"column":2}, False, ""),
])
def test_freeze_state_and_no_json_pollution(invoke, args, frozen, selection):
    result = invoke("freezePanes", args)
    assert result["response"]["success"] is True, result
    assert result["response"]["data"]["frozen"] is frozen
    assert result["frozen"] is frozen
    assert result["first"]["lastRange"] == selection
