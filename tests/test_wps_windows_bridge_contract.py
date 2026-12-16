"""Source-only Windows WPS bridge contract tests; all COM objects are synthetic."""
from pathlib import Path
import collections
import json
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / ".provider_sources/wps-office"
SPEC = ROOT / "provider_specs/wps-office.source.json"


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    if not SOURCE.exists() or not shutil.which("git"):
        pytest.skip("pinned WPS source checkout or git unavailable")
    dest = tmp_path_factory.mktemp("wps-bridge-stack")
    # git apply silently skips paths when cwd is a subdirectory of a parent repo.
    # Give the isolated tree its own repository even under a user-supplied basetemp.
    initialized = subprocess.run(["git", "init", "--quiet"], cwd=dest,
                                 capture_output=True, text=True, timeout=15)
    assert initialized.returncode == 0, initialized.stderr
    relative = "wps-office-mcp/scripts/wps-com.ps1"
    shutil.copytree(SOURCE / "wps-office-mcp/src", dest / "wps-office-mcp/src")
    (dest / relative).parent.mkdir(parents=True)
    shutil.copyfile(SOURCE / relative, dest / relative)
    for name in json.loads(SPEC.read_text(encoding="utf-8"))["patches"]:
        patch = ROOT / name
        def git(*args):
            result = subprocess.run(["git", "apply", "--verbose", *args, str(patch)], cwd=dest,
                                    capture_output=True, text=True, timeout=25)
            assert "Skipped patch" not in result.stderr and "Skipped patch" not in result.stdout, (name, result.stderr)
            return result
        checked = git("--check")
        if checked.returncode:
            assert git("--reverse", "--check").returncode == 0, (name, checked.stderr)
        else:
            applied = git()
            assert applied.returncode == 0, (name, applied.stderr)
    return dest


def test_literal_action_inventory_and_unique_dispatch(stack):
    root = stack / "wps-office-mcp"
    ps = (root / "scripts/wps-com.ps1").read_text(encoding="utf-8-sig")
    labels = re.findall(r'^    "(\w+)" \{', ps, re.M)
    assert len(labels) == len(set(labels)), collections.Counter(labels).most_common(5)
    refs = set()
    for path in (root / "src").rglob("*.ts"):
        text = path.read_text(encoding="utf-8")
        refs.update(re.findall(r'(?:executeMethod|invokeAction)(?:\s*<[\s\S]{0,1500}?>)?\s*\(\s*["\x27](\w+)["\x27]', text))
    assert len(refs) >= 220
    assert not (refs - set(labels)), sorted(refs - set(labels))
    client = (root / "src/client/wps-client.ts").read_text(encoding="utf-8")
    for app, method, alias in [
        ("SPREADSHEET", "findReplace", "findReplaceExcel"),
        ("SPREADSHEET", "addComment", "addExcelComment"),
        ("PRESENTATION", "insertImage", "insertPptImage"),
    ]:
        assert f"appType === WpsAppType.{app} && method === '{method}') action = '{alias}'" in client
        assert alias in labels
    assert "if (!USE_POLL)" in client
    assert "'-ParamsFromStdin'" in client and "ps.stdin.end(paramsJson, 'utf8')" in client
    assert "ps.stdout.setEncoding('utf8')" in client


@pytest.fixture(scope="module")
def powershell():
    path = shutil.which("powershell.exe") or shutil.which("pwsh")
    if not path:
        pytest.skip("PowerShell unavailable")
    return path


def _run(ps, script, action, params, *, stdin=False):
    command = [ps, "-NoProfile", "-NonInteractive", "-File", str(script), "-Action", action]
    payload = params if isinstance(params, str) else json.dumps(params, ensure_ascii=False)
    if stdin:
        command.append("-ParamsFromStdin")
    else:
        command.extend(["-Params", payload])
    result = subprocess.run(command, input=payload.encode("utf-8") if stdin else None,
                            capture_output=True, timeout=20)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    assert not result.stderr.strip(), result.stderr.decode(errors="replace")
    return json.loads(result.stdout.decode("utf-8-sig"))


def test_full_bridge_ast_and_large_utf8_transport(stack, powershell, tmp_path):
    script = stack / "wps-office-mcp/scripts/wps-com.ps1"
    parser = tmp_path / "parse.ps1"
    parser.write_text(
        'param($Path)\n$tokens=$null;$errors=$null\n'
        '[void][System.Management.Automation.Language.Parser]::ParseFile($Path,[ref]$tokens,[ref]$errors)\n'
        'if($errors.Count){$errors | ForEach-Object {Write-Output $_.ToString()};exit 1}\n',
        encoding="utf-8-sig")
    result = subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-File", str(parser), str(script)],
                            capture_output=True, timeout=20)
    assert result.returncode == 0, result.stdout.decode(errors="replace")
    # No Office instances are accessed by ping.
    assert _run(powershell, script, "ping", {"payload": "\u4e2d\u6587\"\\\n" * 16000}, stdin=True)["success"]
    assert _run(powershell, script, "ping", {})["success"]


@pytest.mark.parametrize("params", ["{oops", "[]", "null", "42"])
def test_malformed_params_cannot_dispatch(stack, powershell, params):
    result = _run(powershell, stack / "wps-office-mcp/scripts/wps-com.ps1", "ping", params)
    assert result["success"] is False


MOCKS = r'''
function Make-Collection($items) {
    $collection=[pscustomobject]@{Items=@($items);Count=@($items).Count}
    $collection|Add-Member ScriptMethod Item {
        param($i)
        if($i -is [int]) {
            if($i -lt 1 -or $i -gt $this.Count){throw "Mock collection index out of range"}
            return $this.Items[$i-1]
        }
        foreach($item in $this.Items){if($item.Name -eq $i){return $item}}
        throw "Mock collection item not found"
    }
    return $collection
}
function Make-Sheet($name,$value,$index) {
    $cell=[pscustomobject]@{Count=1;Row=5;Column=1;Value2=$value;Formula="";Comment=$null}
    $cell | Add-Member ScriptMethod AddComment {
        param($comment)
        $this.Comment=[pscustomobject]@{Text=$comment}
        return $true
    }
    $validation=[pscustomobject]@{Deletes=0;Type=0;Formula1="";Formula2="";InCellDropdown=$false}
    $validation | Add-Member ScriptMethod Delete {$this.Deletes++;return $true}
    $validation | Add-Member ScriptMethod Add {param($type,$alert,$operator,$one,$two);$this.Type=$type;$this.Formula1=$one;$this.Formula2=$two;return $true}
    $used=[pscustomobject]@{Count=3;Row=1;Column=1;Rows=@{Count=3};Columns=@{Count=2};Cell=$cell;Changed=$false;Order=0
        Hidden=$true;Style="Default";LastOp="";Copied=$false;FilterField=0;SeriesType=0;SubtotalFunction=0;DuplicateHeader=0;DuplicateColumns=@();Validation=$validation}
    $used | Add-Member ScriptMethod ClearContents {$this.LastOp="contents";return $true}
    $used | Add-Member ScriptMethod ClearFormats {$this.LastOp="formats";return $true}
    $used | Add-Member ScriptMethod Clear {$this.LastOp="all";return $true}
    $used | Add-Member ScriptMethod Insert {$this.LastOp="insert";return $true}
    $used | Add-Member ScriptMethod Delete {$this.LastOp="delete";return $true}
    $used | Add-Member ScriptMethod Group {$this.LastOp="group";return $true}
    $used | Add-Member ScriptMethod Copy {param($dest);$this.Copied=$true;if($dest){$dest.Value2=$this.Cell.Value2};return $true}
    $used | Add-Member ScriptMethod AutoFilter {param($field,$criteria);$this.FilterField=$field;return $true}
    $used | Add-Member ScriptMethod DataSeries {param($rowcol,$type,$date,$step);$this.SeriesType=$type;return $true}
    $used | Add-Member ScriptMethod Subtotal {param($group,$func,$cols,$replace,$page,$below);$this.SubtotalFunction=$func;return $true}
    $used | Add-Member ScriptMethod RemoveDuplicates {param($cols,$header);$this.DuplicateHeader=$header;$this.DuplicateColumns=@($cols);return $true}
    $used | Add-Member ScriptMethod Replace {param($find,$replace,$look,$order,$matchCase);$this.Changed=$true;return $true}
    $used | Add-Member ScriptMethod Sort {param($key,$order);$this.Order=$order;return $true}
    $cells=[pscustomobject]@{Cell=$cell}
    $cells | Add-Member ScriptMethod Item {param($r,$c);return $this.Cell}
    $used | Add-Member NoteProperty Cells $cells
    $sheet=[pscustomobject]@{Name=$name;Index=$index;Cell=$cell;UsedRange=$used;Cells=$cells;LastRange="";Rows=@{Count=1048576};Columns=@{Count=16384}}
    $sheet | Add-Member ScriptMethod Range {
        param($address)
        $this.LastRange=$address
        if ($address -eq "INVALID") {Write-Error "Mock COM range failure";return $null}
        if ($address -match ':') {return $this.UsedRange}
        return $this.Cell
    }
    $sheet | Add-Member ScriptMethod Evaluate {param($formula);return 42}
    $sheet | Add-Member ScriptMethod Delete {
        if ($script:x.DisplayAlerts) {throw "DisplayAlerts was not suppressed"}
        if ($script:mode -eq "delete_error") {Write-Error "Mock delete failure"}
        $items=@($script:sheets.Items | Where-Object {$_.Name -ne $this.Name})
        $script:sheets.Items=$items;$script:sheets.Count=$items.Count
        for($i=0;$i -lt $items.Count;$i++){$items[$i].Index=$i+1}
        return $true
    }
    $sheet | Add-Member ScriptMethod Copy {
        param($before,$after)
        $copy=Make-Sheet ($this.Name+" copy") $this.Cell.Value2 1
        $position=if($after -and $after -isnot [System.Reflection.Missing]){$after.Index}else{$before.Index-1}
        $items=@()
        for($i=0;$i -le $script:sheets.Count;$i++){
            if($i -eq $position){$items+=,$copy}
            if($i -lt $script:sheets.Count){$items+=,$script:sheets.Items[$i]}
        }
        $script:sheets.Items=$items;$script:sheets.Count=$items.Count
        for($i=0;$i -lt $items.Count;$i++){$items[$i].Index=$i+1}
        return $true
    }
    $sheet | Add-Member ScriptMethod Move {
        param($before,$after)
        $other=@($script:sheets.Items|Where-Object {$_.Name -ne $this.Name})
        $items=@()
        foreach($item in $other) {
            if($before -and $before -isnot [System.Reflection.Missing] -and $item.Name -eq $before.Name){$items+=,$this}
            $items+=,$item
            if($after -and $after -isnot [System.Reflection.Missing] -and $item.Name -eq $after.Name){$items+=,$this}
        }
        $script:sheets.Items=$items
        for($i=0;$i -lt $items.Count;$i++){$items[$i].Index=$i+1}
        return $true
    }
    $cell | Add-Member NoteProperty Parent $sheet
    return $sheet
}
$first=Make-Sheet "First" 11 1
$second=Make-Sheet "Second" 42 2
$third=Make-Sheet "Third" 99 3
$script:sheets=[pscustomobject]@{Items=@($first,$second,$third);Count=3}
$script:sheets | Add-Member ScriptMethod Item {
    param($key)
    if($key -is [int]) {return $this.Items[$key-1]}
    foreach($sheet in $this.Items){if($sheet.Name -eq $key){return $sheet}}
    Write-Error "Mock worksheet not found"
}
$firstWindow=[pscustomobject]@{Zoom=100;ActiveSheet=$first;RangeSelection=$first.Cell;FreezePanes=$false;SplitRow=0;SplitColumn=0}
$workbook=[pscustomobject]@{Name="book.xlsx";FullName="C:\one\book.xlsx";Sheets=$script:sheets;ActiveSheet=$first;Windows=(Make-Collection @($firstWindow));Saves=0;Closed=$false}
$workbook|Add-Member ScriptMethod Save {$this.Saves++}
$workbook|Add-Member ScriptMethod Close {param($save);$this.Closed=$true}
$otherSheet=Make-Sheet "First" 777 1
$otherSheets=Make-Collection @($otherSheet)
$otherWindow=[pscustomobject]@{Zoom=100;ActiveSheet=$otherSheet;RangeSelection=$otherSheet.Cell;FreezePanes=$false;SplitRow=0;SplitColumn=0}
$otherBook=[pscustomobject]@{Name="book.xlsx";FullName="C:\two\book.xlsx";Sheets=$otherSheets;ActiveSheet=$otherSheet;Windows=(Make-Collection @($otherWindow));Saves=0;Closed=$false}
$otherBook|Add-Member ScriptMethod Save {$this.Saves++}
$otherBook|Add-Member ScriptMethod Close {param($save);$this.Closed=$true}
$script:x=[pscustomobject]@{
    ActiveWorkbook=$workbook; ActiveSheet=$first; Workbooks=(Make-Collection @($workbook))
    ActiveWindow=$firstWindow; DisplayAlerts=$true; Name="Excel mock"
}
function Get-WpsExcel {return $script:x}
$script:wordText="alpha beta alpha"
$script:wordWrites=0
$script:wordBreak=-1
$script:wordCollapsed=$false
$script:font=@{Color=0}
$script:format=@{LineSpacing=12;LineSpacingRule=0}
function Make-WordRange($start,$end) {
    $range=[pscustomobject]@{Start=$start;End=$end;Font=$script:font;ParagraphFormat=$script:format}
    $find=[pscustomobject]@{Range=$range;Replacement=[pscustomobject]@{}}
    $find.Replacement | Add-Member ScriptMethod ClearFormatting {return $true}
    $find | Add-Member ScriptMethod ClearFormatting {return $true}
    $find | Add-Member ScriptMethod Execute {
        param($search,$case,$whole,$wild,$sounds,$all,$forward,$wrap,$format,$replacement,$replaceMode)
        if($replaceMode -ne 0){throw "Find must not implicitly replace"}
        $comparison=if($case){[System.StringComparison]::Ordinal}else{[System.StringComparison]::OrdinalIgnoreCase}
        $i=$script:wordText.IndexOf($search,[int]$this.Range.Start,$comparison)
        if($i -lt 0){return $false}
        $this.Range.Start=$i;$this.Range.End=$i+$search.Length
        return $true
    }
    $range | Add-Member NoteProperty Find $find
    $range | Add-Member ScriptProperty Text {
        return $script:wordText.Substring($this.Start,$this.End-$this.Start)
    } {
        $value=[string]$args[0]
        $script:wordText=$script:wordText.Substring(0,$this.Start)+$value+$script:wordText.Substring($this.End)
        $this.End=$this.Start+$value.Length
        $script:wordWrites++
    }
    $range | Add-Member ScriptProperty Document {return $script:doc}
    $range | Add-Member ScriptProperty Duplicate {return (Make-WordRange $this.Start $this.End)}
    $range | Add-Member ScriptMethod Collapse {param($direction);$this.Start=$this.End;$script:wordCollapsed=$true;return $true}
    $range | Add-Member ScriptMethod InsertBreak {param($type);if(-not $script:wordCollapsed){throw "Not collapsed"};$script:wordBreak=$type;return $true}
    return $range
}
$doc=[pscustomobject]@{Name="report.docx";FullName="C:\one\report.docx";PageSetup=@{TopMargin=0};Saves=0}
$script:doc=$doc
$doc|Add-Member ScriptMethod Save {$this.Saves++}
$doc | Add-Member ScriptProperty Content {return(Make-WordRange 0 $script:wordText.Length)}
$doc | Add-Member ScriptMethod Range {param($start,$end);return(Make-WordRange $start $end)}
$paragraphs=[pscustomobject]@{Count=1}
$paragraphs | Add-Member ScriptMethod Item {param($i);return @{Range=(Make-WordRange 0 $script:wordText.Length)}}
$doc | Add-Member NoteProperty Paragraphs $paragraphs
$wordWindow=[pscustomobject]@{Selection=@{Range=(Make-WordRange 0 5)}}
$doc|Add-Member NoteProperty Windows (Make-Collection @($wordWindow))
$otherDoc=[pscustomobject]@{Name="report.docx";FullName="C:\two\report.docx";PageSetup=@{TopMargin=0};Saves=0;Windows=(Make-Collection @($wordWindow))}
$otherDoc|Add-Member ScriptMethod Save {$this.Saves++}
$script:word=[pscustomobject]@{ActiveDocument=$doc;Documents=(Make-Collection @($doc));Selection=$wordWindow.Selection;Name="Word mock"}
function Get-WpsWord {return $script:word}
function Make-Shape {
    $fill=[pscustomobject]@{Visible=0;ForeColor=@{RGB=0};SolidSet=$false}
    $fill|Add-Member ScriptMethod Solid {$this.SolidSet=$true;return $true}
    return [pscustomobject]@{
        Name="Shape";Id=17;Fill=$fill;ThreeD=@{RotationX=0;RotationY=0;RotationZ=0;Depth=5;PresetMaterial=1}
        TextFrame=@{TextRange=@{Text="";Font=@{Size=12;Bold=$false;Color=@{RGB=0}};ParagraphFormat=@{Alignment=0}}}
    }
}
$script:shape=Make-Shape
$script:shapeCount=1
$script:picLeft=-1
$shapes=[pscustomobject]@{Shape=$script:shape}
$shapes|Add-Member ScriptMethod Item {param($i);return $this.Shape}
$shapes|Add-Member ScriptMethod AddTextbox {param($a,$b,$c,$d,$e);$script:shapeCount++;return $this.Shape}
$shapes|Add-Member ScriptMethod AddPicture {param($a,$b,$c,$d,$e,$f,$g);$script:shapeCount++;$script:picLeft=$d;return $this.Shape}
$slide=[pscustomobject]@{Shapes=$shapes}
$slides=[pscustomobject]@{Slide=$slide}
$slides|Add-Member ScriptMethod Item {param($i);return $this.Slide}
$presentation=[pscustomobject]@{Slides=$slides;Theme="";Name="slides.pptx";FullName="C:\one\slides.pptx";Saves=0}
$presentation|Add-Member ScriptMethod ApplyTemplate {param($path);$this.Theme=$path;return $true}
$presentation|Add-Member ScriptMethod Save {$this.Saves++}
$view=[pscustomobject]@{Current=1}
$view|Add-Member ScriptMethod GotoSlide {param($i);$this.Current=$i}
$pptWindow=[pscustomobject]@{Presentation=$presentation;View=$view;Selection=@{SlideRange=@{SlideIndex=1};TextRange=@{Text="one"}}}
$presentation|Add-Member NoteProperty Windows (Make-Collection @($pptWindow))
$otherShape=Make-Shape
$otherShapes=Make-Collection @($otherShape)
$otherSlide=[pscustomobject]@{Shapes=$otherShapes}
$otherSlides=Make-Collection @($otherSlide,([pscustomobject]@{Shapes=(Make-Collection @())}))
$otherPres=[pscustomobject]@{Slides=$otherSlides;Name="slides.pptx";FullName="C:\two\slides.pptx";Saves=0}
$otherPres|Add-Member ScriptMethod Save {$this.Saves++}
$otherView=[pscustomobject]@{Current=1}
$otherView|Add-Member ScriptMethod GotoSlide {param($i);$this.Current=$i}
$otherPptWindow=[pscustomobject]@{Presentation=$otherPres;View=$otherView;Selection=@{SlideRange=@{SlideIndex=1};TextRange=@{Text="two"}}}
$otherPres|Add-Member NoteProperty Windows (Make-Collection @($otherPptWindow))
$script:ppt=[pscustomobject]@{ActivePresentation=$presentation;Presentations=(Make-Collection @($presentation));ActiveWindow=$pptWindow;Name="PPT mock"}
function Get-WpsPpt {return $script:ppt}
'''

@pytest.fixture(scope="module")
def mock_script(stack, tmp_path_factory):
    source = (stack / "wps-office-mcp/scripts/wps-com.ps1").read_text(encoding="utf-8-sig")
    marker = '$ErrorActionPreference = "Stop"\n$script:BridgeResponse = $null'
    assert source.count(marker) == 1
    source = source.replace(marker, MOCKS + "\n" + marker)
    marker = "    } | Out-Null\n} catch {"
    assert source.count(marker) == 1
    # One synthetic action exercises non-terminating error and stray-output handling.
    source = source.replace('    default {\n        Output-Json @{ success = $false; error = "Unknown action: $Action" }',
        '''    "__fixtureError" { Write-Error "Mock nonterminating error"; Output-Json @{success=$true} }
    "__fixtureOutput" { $true; Output-Json @{success=$true; data=@{text=$p.text}}; exit }
    "__fixtureDouble" { Output-Json @{success=$true}; Output-Json @{success=$true} }
    "__fixtureLate" { Output-Json @{success=$true}; Write-Error "Mock late error" }
    default {
        Output-Json @{ success = $false; error = "Unknown action: $Action" }''')
    source = source.replace("    & {\nswitch ($Action)", """    $script:mode=$p.testMode
    if ($p.testMode -in @("multi", "wrong_window")) {
        $script:x.Workbooks=Make-Collection @($workbook,$otherBook)
        $script:word.Documents=Make-Collection @($doc,$otherDoc)
        $script:ppt.Presentations=Make-Collection @($presentation,$otherPres)
    }
    if ($p.testMode -eq "wrong_window") {
        $otherPptWindow.Presentation=$presentation
        $otherWindow.ActiveSheet=$first
    }
    if ($p.testMode -eq "multi_window") {
        $workbook.Windows=Make-Collection @($firstWindow,$otherWindow)
        $doc.Windows=Make-Collection @($wordWindow,$wordWindow)
        $presentation.Windows=Make-Collection @($pptWindow,$otherPptWindow)
    }
    & {
switch ($Action)""")
    # Expose only mock state; the actual dispatcher still owns final response serialization.
    source = source.replace("    try {\n        $json = ConvertTo-Json", '''    $script:BridgeResponse.mock=@{
        names=@($script:sheets.Items|ForEach-Object {$_.Name});alerts=$script:x.DisplayAlerts
        firstComment=$first.Cell.Comment;secondComment=$second.Cell.Comment
        firstChanged=$first.UsedRange.Changed;secondChanged=$second.UsedRange.Changed
        firstOrder=$first.UsedRange.Order;formula=$first.Cell.Formula;zoom=$script:x.ActiveWindow.Zoom
        firstLastRange=$first.LastRange;secondLastRange=$second.LastRange;secondOp=$second.UsedRange.LastOp
        secondHidden=$second.UsedRange.Hidden;secondStyle=$second.UsedRange.Style;secondCopied=$second.UsedRange.Copied
        secondFilter=$second.UsedRange.FilterField;secondSeries=$second.UsedRange.SeriesType;secondSubtotal=$second.UsedRange.SubtotalFunction
        secondDuplicateHeader=$second.UsedRange.DuplicateHeader;secondDuplicateColumns=$second.UsedRange.DuplicateColumns
        secondValidation=$second.UsedRange.Validation
        wordText=$script:wordText;wordWrites=$script:wordWrites;breakType=$script:wordBreak
        fontColor=$script:font.Color;lineSpacing=$script:format.LineSpacing;lineRule=$script:format.LineSpacingRule
        shapeCount=$script:shapeCount;fill=$script:shape.Fill.ForeColor.RGB
        threeD=$script:shape.ThreeD;picLeft=$script:picLeft
        firstValue=$first.Cell.Value2;otherValue=$otherSheet.Cell.Value2
        otherFill=$otherShape.Fill.ForeColor.RGB; otherZoom=$otherWindow.Zoom
        wordMargin=$doc.PageSetup.TopMargin;otherWordMargin=$otherDoc.PageSetup.TopMargin
        bookSaves=$workbook.Saves;otherBookSaves=$otherBook.Saves;wordSaves=$doc.Saves;otherWordSaves=$otherDoc.Saves;pptSaves=$presentation.Saves;otherPptSaves=$otherPres.Saves
        firstClosed=$workbook.Closed;otherClosed=$otherBook.Closed
        firstSlide=$view.Current;otherSlide=$otherView.Current
    }
    try {
        $json = ConvertTo-Json''')
    dest = tmp_path_factory.mktemp("wps-bridge-mock") / "bridge.ps1"
    dest.write_text(source, encoding="utf-8-sig")
    return dest


@pytest.fixture
def invoke(powershell, mock_script):
    return lambda action, params: _run(powershell, mock_script, action, params, stdin=True)


@pytest.mark.parametrize("action", ["__fixtureError", "__fixtureDouble", "__fixtureLate"])
def test_shared_dispatch_never_false_success(invoke, action):
    assert invoke(action, {})["success"] is False


def test_output_purity_and_exact_utf8(invoke):
    phrase = "\u4e2d\u6587\"\\\n" * 16000
    result = invoke("__fixtureOutput", {"text":phrase})
    assert result["success"] and result["data"]["text"] == phrase


@pytest.mark.parametrize("action,params,names", [
    ("deleteSheet", {"name":"Second"}, ["First","Third"]),
    ("renameSheet", {"oldName":"Second","newName":"Renamed"}, ["First","Renamed","Third"]),
    ("copySheet", {"name":"Second","newName":"Copied","position":0}, ["Copied","First","Second","Third"]),
    ("copySheet", {"name":"Second","newName":"Copied"}, ["First","Second","Third","Copied"]),
    ("moveSheet", {"name":"Second","position":0}, ["Second","First","Third"]),
    ("moveSheet", {"name":"First","position":2}, ["Second","Third","First"]),
])
def test_sheet_management_exact_target(invoke,action,params,names):
    result=invoke(action,params)
    assert result["success"], result
    assert result["mock"]["names"]==names
    assert result["mock"]["alerts"] is True


@pytest.mark.parametrize("action,params", [
    ("deleteSheet",{"name":"Missing"}),("deleteSheet",{"name":""}),
    ("renameSheet",{"oldName":"Missing","newName":"A"}),
    ("renameSheet",{"oldName":"Second","newName":"First"}),
    ("copySheet",{"name":"Second","position":4}),
    ("moveSheet",{"name":"Second","position":-1}),
    ("deleteSheet",{"name":"Second","testMode":"delete_error"}),
])
def test_sheet_management_invalid_inputs_no_wrong_sheet_mutation(invoke,action,params):
    result=invoke(action,params)
    assert result["success"] is False, result
    assert result["mock"]["names"]==["First","Second","Third"]
    assert result["mock"]["alerts"] is True


def test_find_only_does_not_delete_document_text(invoke):
    result=invoke("findReplace",{"findText":"alpha","replaceText":"","replaceMode":False})
    assert result["success"] and result["data"]["count"]==2
    assert result["mock"]["wordText"]=="alpha beta alpha"
    assert result["mock"]["wordWrites"]==0


@pytest.mark.parametrize("all_matches,text,count", [(True,"X beta X",2),(False,"X beta alpha",1)])
def test_word_replace_count(invoke,all_matches,text,count):
    result=invoke("findReplace",{"findText":"alpha","replaceText":"X","replaceMode":True,"replaceAll":all_matches})
    assert result["success"] and result["data"]["count"]==count
    assert result["mock"]["wordText"]==text


def test_excel_find_replace_does_not_touch_word(invoke):
    result=invoke("findReplaceExcel",{"sheet":"Second","find":"x","replace":"y"})
    assert result["success"] and result["data"]["changed"]
    assert result["mock"]["secondChanged"] and not result["mock"]["firstChanged"]
    assert result["mock"]["wordWrites"]==0
    assert "count" not in result["data"]


def test_excel_comment_exact_sheet(invoke):
    result=invoke("addExcelComment",{"sheet":"Second","cell":"A1","comment":"test"})
    assert result["success"] and result["mock"]["secondComment"]["Text"]=="test"
    assert result["mock"]["firstComment"] is None


@pytest.mark.parametrize("action,params,field,value", [
    ("setZoom",{"percent":150},"zoom",150),
    ("autoSum",{"range":"A1:A3","targetCell":"A5"},"formula","=SUM(A1:A3)"),
    ("sortRange",{"range":"A1:B3","column":2,"ascending":False},"firstOrder",2),
    ("setTextColor",{"color":"#f00"},"fontColor",255),
    ("insertSectionBreak",{"breakType":"continuous"},"breakType",3),
    ("setLineSpacing",{"lineSpacing":1.5,"paragraphIndex":0},"lineSpacing",18),
    ("setShapeFill",{"slideIndex":1,"shapeIndex":1,"color":"#00FF00"},"fill",65280),
    ("create3DText",{"slideIndex":1,"text":"Hi","style":{"depth":0,"material":"metal"}},"shapeCount",2),
    ("insertPptImage",{"slideIndex":1,"path":"mock.png","left":0,"top":0},"picLeft",0),
])
def test_previously_missing_or_mismatched_actions(invoke,action,params,field,value):
    result=invoke(action,params)
    assert result["success"],result
    assert result["mock"][field]==value
    if action=="setLineSpacing":assert result["mock"]["lineRule"]==5
    if action=="create3DText":assert result["mock"]["threeD"]["Depth"]==0


def test_evaluate_formula_returns_actual_scalar(invoke):
    result=invoke("evaluateFormula",{"formula":"=6*7"})
    assert result["success"] and result["data"]["result"]==42


@pytest.mark.parametrize("action,params", [
    ("setZoom",{"percent":401}),("evaluateFormula",{"formula":"=ROW()","cell":"A1"}),
    ("setSlideTheme",{"theme":"unknown named theme"}),("setTextColor",{"color":"not a color"}),
    ("insertSectionBreak",{"breakType":"unknown"}),("setLineSpacing",{"lineSpacing":1.5,"paragraphIndex":2}),
    ("sortRange",{"range":"A1:B3","column":3}),("setCellValue",{"sheet":"","row":1,"col":1,"value":"unsafe"}),
])
def test_unsupported_or_invalid_inputs_fail(invoke,action,params):
    result=invoke(action,params)
    assert result["success"] is False,result


TARGETED_ACTIONS = [
    "deleteCellComment", "getCellComments", "lockCells", "setArrayFormula",
    "insertExcelImage", "setHyperlink", "autoFilter", "copyRange", "pasteRange",
    "fillSeries", "transpose", "textToColumns", "subtotal", "removeDuplicates",
    "setCellStyle", "setBorder", "hideRows", "addDataValidation", "insertRows",
    "insertColumns", "deleteRows", "deleteColumns", "showRows", "showColumns",
    "groupRows", "clearRange",
]


@pytest.mark.parametrize("action", TARGETED_ACTIONS)
def test_all_additional_explicit_sheet_routes_fail_closed(invoke, action):
    result = invoke(action, {"sheet": "Missing"})
    assert result["success"] is False, result
    assert result["error"] == "Office input [worksheet_not_found]: Worksheet not found or no active worksheet in target workbook", result
    assert result["mock"]["firstLastRange"] == result["mock"]["secondLastRange"] == ""


@pytest.mark.parametrize("action,params,field,expected,range_address", [
    ("hideRows", {"row":2,"count":3,"hide":False}, "secondHidden", False, "2:4"),
    ("hideRows", {"startRow":2,"endRow":4}, "secondHidden", True, "2:4"),
    ("showRows", {"startRow":2,"endRow":4}, "secondHidden", False, "2:4"),
    ("showColumns", {"startColumn":"B","endColumn":"C"}, "secondHidden", False, "B:C"),
    ("insertRows", {"row":2,"count":3}, "secondOp", "insert", "2:4"),
    ("deleteRows", {"startRow":2,"count":3}, "secondOp", "delete", "2:4"),
    ("insertColumns", {"column":"C","count":2}, "secondOp", "insert", "C:D"),
    ("deleteColumns", {"column":3,"count":2}, "secondOp", "delete", "C:D"),
    ("groupRows", {"startRow":2,"endRow":4}, "secondOp", "group", "2:4"),
    ("clearRange", {"range":"A1:B3","type":"contents"}, "secondOp", "contents", "A1:B3"),
    ("setCellStyle", {"range":"A1:B3","style":"Good"}, "secondStyle", "Good", "A1:B3"),
    ("copyRange", {"source":"A1:B3","destination":"E1"}, "secondCopied", True, "E1"),
    ("autoFilter", {"range":"A1:B3","column":"B","criteria":"X"}, "secondFilter",2,"A1:B3"),
    ("fillSeries", {"range":"A1:B3","type":"linear","direction":"down"}, "secondSeries",-4132,"A1:B3"),
    ("subtotal", {"range":"A1:B3","groupBy":"A","function":"sum","columns":["B"]}, "secondSubtotal",-4157,"A1:B3"),
    ("removeDuplicates", {"range":"A1:B3","hasHeader":False}, "secondDuplicateHeader",2,"A1:B3"),
])
def test_additional_range_contracts(invoke, action, params, field, expected, range_address):
    result = invoke(action, dict(params,sheet="Second"))
    assert result["success"], result
    assert result["mock"]["firstLastRange"] == ""
    assert result["mock"]["secondLastRange"] == range_address
    assert result["mock"][field] == expected
    if action == "removeDuplicates":
        assert result["mock"]["secondDuplicateColumns"]==[1,2]
        assert result["data"]["countsVerified"] is False
        assert "removedCount" not in result["data"]


def test_validation_contract_and_prevalidation(invoke):
    invalid=invoke("addDataValidation",{"sheet":"Second","range":"A1:B3","type":"whole","formula":"abc,5"})
    assert invalid["success"] is False
    assert invalid["mock"]["secondValidation"]["Deletes"] == 0
    valid=invoke("addDataValidation",{"sheet":"Second","range":"A1:B3","type":"whole","formula":"1,5"})
    assert valid["success"], valid
    assert valid["mock"]["secondValidation"]["Deletes"] == 1
    assert valid["mock"]["secondValidation"]["Formula1"] == "1"
    assert valid["mock"]["secondValidation"]["Formula2"] == "5"


def test_invalid_clear_type_never_clears_all(invoke):
    result = invoke("clearRange",{"sheet":"Second","range":"A1:B3","type":"typo"})
    assert result["success"] is False
    assert result["mock"]["secondOp"] == ""


@pytest.mark.parametrize("action,params", [
    ("deleteRows", {"startRow":0,"count":1}),("deleteRows",{"startRow":1,"count":0}),
    ("deleteColumns",{"column":2.5,"count":1}),("deleteColumns",{"column":"C","count":-1}),
    ("hideRows",{"startRow":4,"endRow":2}),("showColumns",{"startColumn":"D","endColumn":"B"}),
])
def test_invalid_intervals_before_mutation(invoke,action,params):
    result=invoke(action,dict(params,sheet="Second"))
    assert result["success"] is False
    assert result["mock"]["secondOp"] == ""


# Multi-document contract: same basename in distinct directories, active object
# deliberately differs from an explicitly requested target.
@pytest.mark.parametrize("action,params", [
    ("setCellValue", {"row":1,"col":1,"value":900}),
    ("setPageSetup", {"topMargin":2}),
    ("setShapeFill", {"slideIndex":1,"shapeIndex":1,"color":"red"}),
    ("closeWorkbook", {}),
    ("save", {"appType":"excel"}),
    ("save", {}),
    ("getSelectedText", {}),
    ("setSelectedText", {"text":"unsafe"}),
    ("convertToPDF", {}),
    ("convertFormat", {"targetFormat":"xlsx"}),
])
def test_multi_document_ambiguity_rejects_before_write(invoke, action, params):
    result = invoke(action, {**params,"testMode":"multi"})
    assert not result["success"], result
    state = result["mock"]
    assert state["firstValue"] == 11 and state["otherValue"] == 777
    assert state["wordMargin"] == state["otherWordMargin"] == 0
    assert state["fill"] == state["otherFill"] == 0
    assert state["bookSaves"] == state["otherBookSaves"] == state["wordSaves"] == state["pptSaves"] == 0
    assert state["wordWrites"] == 0
    assert not state["firstClosed"] and not state["otherClosed"]


@pytest.mark.parametrize("target", ["book.xlsx", r"C:\missing\book.xlsx", "", 42])
def test_ambiguous_or_missing_excel_selector_never_falls_back(invoke,target):
    result = invoke("setCellValue", {"row":1,"col":1,"value":900,"targetDocument":target,"testMode":"multi"})
    assert not result["success"], result
    assert result["mock"]["firstValue"] == 11 and result["mock"]["otherValue"] == 777


@pytest.mark.parametrize("target", [r"C:\two\book.xlsx", "c:/TWO/BOOK.XLSX"])
def test_exact_excel_target_written_without_activating_it(invoke,target):
    result = invoke("setCellValue", {"row":1,"col":1,"value":900,"targetDocument":target,"sheet":"First","testMode":"multi"})
    assert result["success"], result
    assert result["mock"]["firstValue"] == 11 and result["mock"]["otherValue"] == 900
    assert result["target"]["path"] == r"C:\two\book.xlsx"


def test_zero_sheet_sentinel_is_safe_with_pinned_workbook(invoke):
    result = invoke("setCellValue", {"row":1,"col":1,"value":900,"targetDocument":r"C:\two\book.xlsx","sheet":0,"testMode":"multi"})
    assert result["success"], result
    assert result["mock"]["firstValue"] == 11 and result["mock"]["otherValue"] == 900


def test_word_object_mutation_uses_exact_inactive_document(invoke):
    result = invoke("setPageSetup", {"topMargin":2,"targetDocument":r"C:\two\report.docx","testMode":"multi"})
    assert result["success"], result
    assert result["mock"]["wordMargin"] == 0
    assert result["mock"]["otherWordMargin"] == pytest.approx(56.7)


def test_ppt_object_mutation_uses_exact_inactive_presentation(invoke):
    result = invoke("setShapeFill", {"slideIndex":1,"shapeIndex":1,"color":"red","targetDocument":r"C:\two\slides.pptx","testMode":"multi"})
    assert result["success"], result
    assert result["mock"]["fill"] == 0 and result["mock"]["otherFill"] == 255


def test_ppt_legacy_selector_conflict_never_writes(invoke):
    result = invoke("setShapeFill", {"slideIndex":1,"shapeIndex":1,"color":"red",
        "targetDocument":r"C:\two\slides.pptx","presentationName":r"C:\one\slides.pptx","testMode":"multi"})
    assert not result["success"], result
    assert result["mock"]["fill"] == result["mock"]["otherFill"] == 0


@pytest.mark.parametrize("kind,target,field", [
    ("excel",r"C:\two\book.xlsx","otherBookSaves"),
    ("word",r"C:\two\report.docx","otherWordSaves"),
    ("ppt",r"C:\two\slides.pptx","otherPptSaves"),
])
def test_shared_save_picks_explicit_app_and_document_only(invoke,kind,target,field):
    result = invoke("save", {"appType":kind,"targetDocument":target,"testMode":"multi"})
    assert result["success"], result
    assert result["target"]["appType"] == kind
    for name in ("bookSaves","otherBookSaves","wordSaves","otherWordSaves","pptSaves","otherPptSaves"):
        assert result["mock"][name] == int(name == field)


def test_close_workbook_name_is_exact_path_alias(invoke):
    result = invoke("closeWorkbook", {"name":r"C:\two\book.xlsx","saveChanges":False,"testMode":"multi"})
    assert result["success"], result
    assert not result["mock"]["firstClosed"] and result["mock"]["otherClosed"]


def test_active_workbook_discovery_retains_explicit_active_semantics(invoke):
    result = invoke("getActiveWorkbook", {"testMode":"multi"})
    assert result["success"], result
    assert result["data"]["path"] == r"C:\one\book.xlsx"


def test_word_cursor_rejects_nonactive_explicit_target(invoke):
    result = invoke("setTextColor", {"color":"red","targetDocument":r"C:\two\report.docx","testMode":"multi"})
    assert not result["success"], result
    assert result["mock"]["fontColor"] == 0


def test_ppt_slide_switch_uses_bound_window(invoke):
    result = invoke("switchSlide", {"index":2,"targetDocument":r"C:\two\slides.pptx","testMode":"multi"})
    assert result["success"], result
    assert result["mock"]["firstSlide"] == 1 and result["mock"]["otherSlide"] == 2


def test_excel_zoom_uses_bound_window(invoke):
    result = invoke("setZoom", {"percent":150,"targetDocument":r"C:\two\book.xlsx","testMode":"multi"})
    assert result["success"], result
    assert result["mock"]["zoom"] == 100 and result["mock"]["otherZoom"] == 150


@pytest.mark.parametrize("action,params", [
    ("setZoom", {"percent":150,"targetDocument":r"C:\two\book.xlsx"}),
    ("switchSlide", {"index":2,"targetDocument":r"C:\two\slides.pptx"}),
])
def test_window_owner_mismatch_rejects_before_write(invoke,action,params):
    result = invoke(action,{**params,"testMode":"wrong_window"})
    assert not result["success"], result
    assert result["mock"]["zoom"] == result["mock"]["otherZoom"] == 100
    assert result["mock"]["firstSlide"] == result["mock"]["otherSlide"] == 1


@pytest.mark.parametrize("action,params", [
    ("setZoom", {"percent":150}),
    ("setTextColor", {"color":"red"}),
    ("switchSlide", {"index":2}),
    ("setSelectedText", {"text":"unsafe","appType":"word"}),
])
def test_multiple_windows_reject_cursor_or_window_mutation(invoke,action,params):
    result = invoke(action,{**params,"testMode":"multi_window"})
    assert not result["success"], result
    assert result["mock"]["zoom"] == 100 and result["mock"]["fontColor"] == 0
    assert result["mock"]["firstSlide"] == 1 and result["mock"]["wordWrites"] == 0


def test_type_script_target_context_is_request_local(stack):
    node = shutil.which("node")
    typescript = SOURCE / "wps-office-mcp/node_modules/typescript"
    if not node or not typescript.exists():
        pytest.skip("Node or pinned source TypeScript dependencies unavailable")
    target_file = stack / "wps-office-mcp/src/client/office-target.ts"
    js = r'''
const assert = require('assert/strict');
const fs = require('fs');
const Module = require('module');
const ts = require(process.argv[1]);
const filename = process.argv[2];
const mod = new Module(filename);
mod._compile(ts.transpileModule(fs.readFileSync(filename,'utf8'), {
  compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022},
}).outputText, filename);
const api = mod.exports;
const definition = name => ({name,description:'sample',inputSchema:{type:'object',properties:{}}});
const sleep = ms => new Promise(r => setTimeout(r,ms));
(async () => {
 if (process.platform !== 'win32') return;
 assert.equal(api.officeTargetDefinition(definition('wps_excel_write_range')).inputSchema.properties.targetDocument.type,'string');
 assert.deepEqual(api.officeTargetDefinition(definition('wps_common_save')).inputSchema.properties.appType.enum,['excel','word','ppt']);
 assert.equal(api.officeTargetDefinition(definition('wps_excel_get_open_workbooks')).inputSchema.properties.targetDocument,undefined);
 const run = (name, selector, wait) => api.withOfficeTarget(name,{targetDocument:selector},async () => {
   await sleep(wait);
   assert.equal(api.applyOfficeTarget({range:'A1'}).targetDocument,selector);
   api.recordOfficeTarget({target:{appType:'excel',name:selector,path:'C:/exact/'+selector}});
   await sleep(25-wait);
   assert.equal(api.applyOfficeTarget({}).targetDocument,'C:/exact/'+selector);
   return {success:true,content:[]};
 });
 const [a,b] = await Promise.all([run('wps_excel_write_range','a.xlsx',5),run('wps_excel_write_range','b.xlsx',20)]);
 assert.match(a.content[0].text,/a\.xlsx/);
 assert.match(b.content[0].text,/b\.xlsx/);
 assert.deepEqual(api.applyOfficeTarget({range:'A2'}),{range:'A2'});
 await assert.rejects(api.withOfficeTarget('wps_excel_write_range',{targetDocument:''},async()=>{throw Error('should not run')}));
 await assert.rejects(api.withOfficeTarget('wps_common_save',{appType:'invalid'},async()=>{throw Error('should not run')}));
 const shared = await api.withOfficeTarget('wps_common_save',{appType:'word',targetDocument:'x.docx'},async()=>{
   assert.deepEqual(api.applyOfficeTarget({}),{targetDocument:'x.docx',appType:'word'});
   return {success:true,content:[]};
 });
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([node,"-e",js,str(typescript),str(target_file)],capture_output=True,text=True,timeout=15)
    assert result.returncode == 0, result.stderr



def test_missing_sheet_in_explicit_workbook_does_not_use_active_workbook(invoke):
    result = invoke("setCellValue", {"row":1,"col":1,"value":900,"targetDocument":r"C:\two\book.xlsx","sheet":"Second","testMode":"multi"})
    assert not result["success"], result
    assert result["mock"]["firstValue"] == 11 and result["mock"]["otherValue"] == 777
