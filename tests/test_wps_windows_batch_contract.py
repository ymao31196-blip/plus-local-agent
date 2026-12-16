"""P8 source-only batch/cleanup fault injection, no real Office access."""
import pytest
from test_wps_windows_bridge_contract import stack,powershell,_run,SOURCE
import shutil
import subprocess

MOCKS = r'''
function New-Items($items) {
    $o=[pscustomobject]@{Items=@($items)}
    $o|Add-Member ScriptProperty Count {return $this.Items.Count}
    $o|Add-Member ScriptMethod Item {
        param($i)
        if($i -is [int]){
            if($i -lt 1 -or $i -gt $this.Count){throw "Invalid mock index"}
            return $this.Items[$i-1]
        }
        foreach($item in $this.Items){if($item.Name -ieq $i){return $item}}
        throw "Missing mock item: $i"
    }
    return $o
}
function New-TextShape($id,$type,$placeholder,$text,$left,$size=18) {
    $font=[pscustomobject]@{Id=$id;RawName="Old";Size=$size;Color=$null}
    $font|Add-Member ScriptProperty Name {return $this.RawName} {
        if($this.Id -eq 2 -and $script:mode -eq "font_failure"){throw "Injected font failure"}
        if($this.Id -eq 2 -and $script:mode -eq "font_noop"){return}
        $this.RawName=$args[0]
    }
    $color=[pscustomobject]@{Id=$id;Raw=0}
    $color|Add-Member ScriptProperty RGB {return $this.Raw} {
        if($this.Id -eq 2 -and $script:mode -eq "color_noop"){return}
        $this.Raw=$args[0]
    }
    $font.Color=$color
    $tr=[pscustomobject]@{Id=$id;Raw=$text;Font=$font}
    $tr|Add-Member ScriptProperty Text {
        if($this.Id -eq 2 -and $script:mode -eq "read_failure"){throw "Injected text read failure"}
        return $this.Raw
    } {
        if($this.Id -eq 2 -and $script:mode -eq "text_failure"){throw "Injected text write failure"}
        if($this.Id -eq 2 -and $script:mode -eq "text_noop"){return}
        if($this.Id -ge 100 -and $script:mode -eq "new_text_failure"){throw "Injected new slide text failure"}
        $this.Raw=$args[0]
    }
    $frame=[pscustomobject]@{TextRange=$tr}
    $frame|Add-Member ScriptProperty HasText {return ($this.TextRange.Raw.Length -gt 0)}
    $shape=[pscustomobject]@{Id=$id;Name="Shape $id";Type=$type;HasTable=$false;HasTextFrame=$true;TextFrame=$frame;PlaceholderFormat=@{Type=$placeholder};RawLeft=$left;Top=0;Width=10;Height=10}
    $shape|Add-Member ScriptProperty Left {return $this.RawLeft} {
        if($this.Id -eq 2 -and $script:mode -eq "position_noop"){return}
        $this.RawLeft=$args[0]
    }
    return $shape
}
function New-Sequence {
    $seq=New-Items @()
    $seq|Add-Member ScriptMethod AddEffect {
        param($shape,$type,$level,$trigger)
        if($script:mode -eq "anim_failure"){throw "Injected animation failure"}
        $effect=[pscustomobject]@{Shape=$shape;EffectType=$type;Timing=@{Duration=0}}
        if($script:mode -eq "anim_wrong_type"){$effect.EffectType=10}
        if($script:mode -ne "anim_noop"){$this.Items+=,$effect}
        return $effect
    }
    return $seq
}
function New-Slide($idx,$shapes) {
    return [pscustomobject]@{SlideIndex=$idx;Shapes=(New-Items $shapes);TimeLine=@{MainSequence=(New-Sequence)};Layout=2}
}
$s1=New-TextShape 1 14 1 "foo foo" 0 30
$s2=New-TextShape 2 14 2 "foo body" 30
$s3=New-TextShape 3 14 4 "subtitle" 100
$s4=New-TextShape 4 1 0 "other" 70
$s4.HasTextFrame=$false
$child=New-TextShape 5 17 0 "foo group" 0
$group=[pscustomobject]@{Id=6;Name="Group";Type=6;GroupItems=(New-Items @($child));HasTable=$false;HasTextFrame=$false;Left=150;Top=0;Width=10;Height=10}
$cellShape=New-TextShape 7 17 0 "foo table" 0
$tbl=[pscustomobject]@{Rows=@{Count=1};Columns=@{Count=1};CellShape=$cellShape}
$tbl|Add-Member ScriptMethod Cell {param($r,$c);return @{Shape=$this.CellShape}}
$table=[pscustomobject]@{Id=8;Name="Table";Type=19;HasTable=$true;HasTextFrame=$false;Table=$tbl;Left=180;Top=0;Width=10;Height=10}
$s5=New-TextShape 9 14 1 "foo page2" 0 30
$s6=New-TextShape 10 14 2 "second body" 30
$slide1=New-Slide 1 @($s1,$s2,$s3,$s4,$group,$table)
$slide2=New-Slide 2 @($s5,$s6)
$slides=New-Items @($slide1,$slide2)
$slides|Add-Member ScriptMethod Add {
    param($pos,$layout)
    $shapes=@()
    if($layout -ne 12){
        $shapes+=,(New-TextShape 100 14 1 "" 0 30)
        if($script:mode -ne "missing_content"){
            $ph=if($layout -eq 1){4}else{7}
            $shapes+=,(New-TextShape 101 14 $ph "" 20)
        }
    }
    $new=New-Slide $pos $shapes
    $items=@()
    for($i=1;$i -le $this.Count+1;$i++){
        if($i -eq $pos){$items+=,$new}
        if($i -le $this.Count){$items+=,$this.Items[$i-1]}
    }
    $this.Items=$items
    for($i=1;$i -le $this.Count;$i++){$this.Items[$i-1].SlideIndex=$i}
    return $new
}
$pres=[pscustomobject]@{Name="batch.pptx";FullName="C:\mock\batch.pptx";Slides=$slides}
$script:ppt=[pscustomobject]@{Presentations=(New-Items @($pres));ActivePresentation=$pres}
function Get-WpsPpt {return $script:ppt}

function New-PivotField($name,$source,$orientation,$value=$false,$fun=-4157) {
    $f=[pscustomobject]@{Name=$name;SourceName=$source;RawOrient=$orientation;Position=1;IsValue=$value;RawFunction=$fun}
    $f|Add-Member ScriptProperty Orientation {return $this.RawOrient} {
        if($this.IsValue -and $args[0] -eq 0){
            if($script:mode -eq "pivot_remove_failure"){throw "Injected remove failure"}
            if($script:mode -eq "pivot_remove_noop"){return}
            $cap=$this.Name
            $script:values.Items=@($script:values.Items|Where-Object {$_.Name -ne $cap})
        }
        if($this.Name -eq "Month" -and $script:mode -eq "pivot_orientation_noop"){return}
        if($this.Name -eq "Month" -and $script:mode -eq "pivot_orientation_fail"){throw "Injected orientation failure"}
        $this.RawOrient=$args[0]
    }
    $f|Add-Member ScriptProperty Function {return $this.RawFunction} {
        if($script:mode -eq "pivot_function_noop"){return}
        $this.RawFunction=$args[0]
    }
    return $f
}
$region=New-PivotField "Region" "Region" 0
$month=New-PivotField "Month" "Month" 0
$sales=New-PivotField "Sales" "Sales" 0
$script:values=New-Items @((New-PivotField "SUM of Sales" "Sales" 4 $true))
$pivot=[pscustomobject]@{Name="Pivot 1";Fields=(New-Items @($region,$month,$sales));RefreshCalls=0}
$pivot|Add-Member ScriptMethod PivotFields {param($name);return $this.Fields.Item($name)}
$pivot|Add-Member ScriptMethod DataFields {return $script:values}
$pivot|Add-Member ScriptMethod AddDataField {
    param($field,$caption,$func)
    $v=New-PivotField $caption $field.SourceName 4 $true $func
    if($script:mode -ne "pivot_add_noop"){$script:values.Items+=,$v}
    return $v
}
$pivot|Add-Member ScriptMethod RefreshTable {
    $this.RefreshCalls++
    if($script:mode -eq "refresh_fail"){throw "Injected refresh error"}
    return ($script:mode -ne "refresh_false")
}
function New-Chart($name) {
    $inner=[pscustomobject]@{}
    $inner|Add-Member ScriptMethod Paste {if($script:mode -eq "paste_fail"){throw "Injected paste error"}}
    $inner|Add-Member ScriptMethod Export {
        param($path,$format)
        if($script:mode -eq "export_missing"){return $true}
        if($script:mode -eq "export_corrupt"){[IO.File]::WriteAllText($path,"not an image file")}
        else{[IO.File]::WriteAllBytes($path, [Convert]::FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+X2ioAAAAASUVORK5CYII="))}
        return ($script:mode -ne "export_false")
    }
    $chart=[pscustomobject]@{Name=$name;Chart=$inner}
    $chart|Add-Member ScriptMethod Delete {
        if($script:mode -eq "cleanup_fail"){throw "Injected chart delete failure"}
        if($script:mode -eq "cleanup_noop"){return}
        $n=$this.Name
        $script:charts.Items=@($script:charts.Items|Where-Object {$_.Name -ne $n})
    }
    return $chart
}
$script:charts=New-Items @((New-Chart "Original"))
$script:charts|Add-Member ScriptMethod Add {
    param($x,$y,$w,$h)
    if($script:mode -eq "chart_wrong_id"){return $this.Items[0]}
    $new=New-Chart "Temporary"
    $this.Items+=,$new
    if($script:mode -eq "chart_add_after_fail"){throw "Injected add error after creation"}
    return $new
}
$range=[pscustomobject]@{Parent=$null;Areas=@{Count=1};Width=100;Height=80;PivotTable=$pivot;Value2=12;Formula="=1+11"}
$range|Add-Member ScriptMethod CopyPicture {param($appearance,$format);$script:copyCalls++}
$range|Add-Member ScriptProperty DirectPrecedents {throw "Injected precedents error"}
$sheet=[pscustomobject]@{Name="Sheet";RangeObj=$range;Pivots=(New-Items @($pivot))}
$range.Parent=$sheet
$sheet|Add-Member ScriptMethod Range {param($address);if($address -notin @("A1","A1:A2")){throw "Invalid range"};return $this.RangeObj}
$sheet|Add-Member ScriptMethod PivotTables {return $this.Pivots}
$sheet|Add-Member ScriptMethod ChartObjects {return $script:charts}
$book=[pscustomobject]@{Name="batch.xlsx";FullName="C:\mock\batch.xlsx";ActiveSheet=$sheet;Sheets=(New-Items @($sheet))}
$script:x=[pscustomobject]@{Workbooks=(New-Items @($book));ActiveWorkbook=$book}
function Get-WpsExcel {return $script:x}
$doc=[pscustomobject]@{Name="batch.docx";FullName="C:\mock\batch.docx";TrackRevisions=$true}
$doc|Add-Member ScriptProperty Revisions {throw "Injected revision read error"}
$script:word=[pscustomobject]@{Documents=(New-Items @($doc));ActiveDocument=$doc}
function Get-WpsWord {return $script:word}
'''
SETUP = r'''    $script:mode=$p.testMode
    $script:copyCalls=0
    if($script:mode -eq "pivot_ambiguous"){$script:values.Items+=,(New-PivotField "COUNT of Sales" "Sales" 4 $true -4112)}
    if($script:mode -eq "duplicate_body"){$s3.PlaceholderFormat.Type=2}
    if($script:mode -eq "bad_shape_flag"){$s2.HasTable=-2}
    if($script:mode -eq "missing_title"){$s1.PlaceholderFormat.Type=2}
'''
STATE = r'''    $script:BridgeResponse.mock=@{
        texts=@(@($s1,$s2,$s3,$s4,$child,$cellShape,$s5,$s6)|ForEach-Object {@{id=$_.Id;value=$_.TextFrame.TextRange.Raw;font=$_.TextFrame.TextRange.Font.RawName;color=$_.TextFrame.TextRange.Font.Color.Raw;left=$_.RawLeft}})
        slideCount=$slides.Count
        newTexts=@($slides.Items|ForEach-Object {$_.Shapes.Items|Where-Object {$_.Id -ge 100}|ForEach-Object {$_.TextFrame.TextRange.Raw}})
        animations=@($slide1.TimeLine.MainSequence.Items|ForEach-Object {@{shape=$_.Shape.Id;type=$_.EffectType;duration=$_.Timing.Duration}})
        secondAnimations=$slide2.TimeLine.MainSequence.Count
        orientation=@($region.Orientation,$month.Orientation,$sales.Orientation)
        valueFields=@($script:values.Items|ForEach-Object {@{name=$_.Name;source=$_.SourceName;func=$_.RawFunction}})
        refreshCalls=$pivot.RefreshCalls;charts=@($script:charts.Items|ForEach-Object {$_.Name});copyCalls=$script:copyCalls
    }
'''

@pytest.fixture(scope="module")
def batch_script(stack,tmp_path_factory):
    source=(stack/"wps-office-mcp/scripts/wps-com.ps1").read_text(encoding="utf-8-sig")
    marker='$ErrorActionPreference = "Stop"\n$script:BridgeResponse = $null'
    assert source.count(marker)==1
    source=source.replace(marker,MOCKS+"\n"+marker)
    marker="    & {\nswitch ($Action)"
    assert source.count(marker)==1
    source=source.replace(marker,SETUP+marker)
    marker="    try {\n        $json = ConvertTo-Json"
    assert source.count(marker)==1
    source=source.replace(marker,STATE+marker)
    dest=tmp_path_factory.mktemp("p8-mock")/"bridge.ps1"
    dest.write_text(source,encoding="utf-8-sig")
    return dest

@pytest.fixture
def invoke_batch(powershell,batch_script):
    return lambda action,params: _run(powershell,batch_script,action,params,stdin=True)

def state(r):
    return {x["id"]:x for x in r["mock"]["texts"]}

def test_batch_replace_counts_occurrences_in_groups_tables(invoke_batch):
    r=invoke_batch("replacePptText",{"find":"foo","replace":"bar"})
    assert r["success"],r
    assert r["data"]["count"]==6 and r["data"]["framesChanged"]==5
    assert state(r)[1]["value"]=="bar bar" and state(r)[5]["value"]=="bar group"
    assert state(r)[7]["value"]=="bar table" and state(r)[9]["value"]=="bar page2"

@pytest.mark.parametrize("mode",["text_failure","text_noop"])
def test_batch_replace_partial_failure(invoke_batch,mode):
    r=invoke_batch("replacePptText",{"find":"foo","replace":"bar","testMode":mode})
    assert not r["success"],r
    assert r["data"]["batch"]["completedCount"]==1
    assert "inspect before retry" in r["error"]
    assert state(r)[1]["value"]=="bar bar" and state(r)[2]["value"]=="foo body" and state(r)[5]["value"]=="foo group"

@pytest.mark.parametrize("mode",["read_failure","bad_shape_flag"])
def test_batch_replace_preflight_failure_before_write(invoke_batch,mode):
    r=invoke_batch("replacePptText",{"find":"foo","replace":"bar","testMode":mode})
    assert not r["success"],r
    assert state(r)[1]["value"]=="foo foo"

def test_batch_replace_literal_not_fuzzy(invoke_batch):
    r=invoke_batch("replacePptText",{"find":"foo\nfoo","replace":"bar"})
    assert r["success"] and r["data"]["count"]==0
    assert state(r)[1]["value"]=="foo foo"

@pytest.mark.parametrize("action",["unifyFont","slide.unifyFont"])
def test_font_respects_page_and_title_filter(invoke_batch,action):
    r=invoke_batch(action,{"slideIndex":1,"fontName":"New","includeTitle":False,"includeBody":True})
    assert r["success"],r
    s=state(r)
    assert s[1]["font"]=="Old" and s[2]["font"]=="New" and s[5]["font"]=="New" and s[7]["font"]=="New"
    assert s[9]["font"]=="Old" and r["data"]["slideCount"]==1 and r["data"]["count"]==4

@pytest.mark.parametrize("mode",["font_failure","font_noop","color_noop"])
def test_style_partial_failure(invoke_batch,mode):
    action="applyColorScheme" if mode=="color_noop" else "unifyFont"
    params={"scheme":"ocean"} if mode=="color_noop" else {"fontName":"New"}
    r=invoke_batch(action,{**params,"slideIndex":1,"testMode":mode})
    assert not r["success"],r
    assert r["data"]["batch"]["completedCount"]==1 and "inspect before retry" in r["error"]

def test_color_scheme_respects_page_and_real_rgb(invoke_batch):
    r=invoke_batch("applyColorScheme",{"scheme":"ocean","slideIndex":1})
    assert r["success"],r
    assert state(r)[1]["color"]==0xD47800 and state(r)[2]["color"]==0x333333
    assert state(r)[9]["color"]==0 and r["data"]["appliedSlides"]==1

@pytest.mark.parametrize("action,params",[
    ("applyColorScheme",{"scheme":"unknown","slideIndex":1}),
    ("unifyFont",{"fontName":"New","slideIndex":3}),
    ("unifyFont",{"fontName":"New","includeTitle":False,"includeBody":False}),
])
def test_styles_bad_parameters_no_writes(invoke_batch,action,params):
    r=invoke_batch(action,params)
    assert not r["success"],r
    assert all(s["font"]=="Old" and s["color"]==0 for s in r["mock"]["texts"])

@pytest.mark.parametrize("action,params",[
    ("autoBeautifySlide",{"slideIndex":1}),
    ("beautifyAllSlides",{"style":"academic"}),
    ("beautifySlide",{"slideIndex":"all","style":{"colorScheme":"minimal","font":"New"}}),
    ("slide.beautify",{"slideIndex":1,"style":{"colorScheme":"tech","font":"New"}}),
])
def test_beautify_truthful_operation_contract(invoke_batch,action,params):
    r=invoke_batch(action,params)
    assert r["success"],r
    assert "apply_color_scheme" in [x["operation"] for x in r["data"]["operations"]]
    assert all(x["operation"] in ("unify_font","apply_color_scheme") for x in r["data"]["operations"])
    if isinstance(params.get("style"),dict):assert state(r)[1]["font"]=="New"
    if params.get("slideIndex")==1:assert state(r)[9]["color"]==0

@pytest.mark.parametrize("action,prop,id",[
    ("setSlideTitle","title",1),("setSlideSubtitle","subtitle",3),("setSlideContent","content",2),
])
def test_placeholder_exact_role(invoke_batch,action,prop,id):
    r=invoke_batch(action,{"slideIndex":1,prop:"new"})
    assert r["success"],r
    assert state(r)[id]["value"]=="new"
    assert state(r)[9]["value"]=="foo page2"

@pytest.mark.parametrize("action,params,mode",[
    ("setSlideContent",{"slideIndex":1,"content":"new"},"duplicate_body"),
    ("setSlideTitle",{"slideIndex":1,"title":"new"},"missing_title"),
    ("setSlideContent",{"slideIndex":1,"content":"new"},"text_noop"),
])
def test_placeholder_failure_not_success(invoke_batch,action,params,mode):
    r=invoke_batch(action,{**params,"testMode":mode})
    assert not r["success"],r
    assert state(r)[1]["value"]=="foo foo" and state(r)[2]["value"]=="foo body"

@pytest.mark.parametrize("action",["addSlide","slide.add"])
def test_slide_create_fills_body_not_subtitle_enum(invoke_batch,action):
    r=invoke_batch(action,{"layout":"title_content","title":"T","content":"C"})
    assert r["success"],r
    assert r["mock"]["slideCount"]==3 and r["mock"]["newTexts"]==["T","C"]

@pytest.mark.parametrize("params,mode,slide_count",[
    ({"layout":"blank","title":"T"},None,2),
    ({"layout":"two_column","content":"C"},None,2),
    ({"layout":"wrong"},None,2),
    ({"layout":"title_content","position":0},None,2),
    ({"layout":"title_content","content":"C"},"missing_content",3),
    ({"layout":"title_content","title":"T"},"new_text_failure",3),
])
def test_slide_create_preflight_or_partial_status(invoke_batch,params,mode,slide_count):
    r=invoke_batch("addSlide",{**params,"testMode":mode})
    assert not r["success"],r
    assert r["mock"]["slideCount"]==slide_count
    if slide_count==3:assert r["data"]["batch"]["completedCount"]==1

def test_distribution_only_explicit_indices(invoke_batch):
    r=invoke_batch("smartDistribute",{"slideIndex":1,"shapeIndices":[1,2,3]})
    assert r["success"],r
    s=state(r)
    assert s[2]["left"]==50 and s[4]["left"]==70 and s[9]["left"]==0

@pytest.mark.parametrize("params",[
    {"shapeIndices":[1,1,3]},{"shapeIndices":[1,2,99]},{"shapes":["Shape 1","missing"]},
    {"shapeIndices":[1]},{"shapeIndices":[1,2],"direction":"wrong"},
    {"shapeIndices":[1,2],"shapes":["Shape 1","Shape 2"]}, {},
])
def test_distribution_missing_duplicate_invalid_no_write(invoke_batch,params):
    r=invoke_batch("smartDistribute",{"slideIndex":1,**params})
    assert not r["success"],r
    assert state(r)[2]["left"]==30

def test_distribution_readback_failure(invoke_batch):
    r=invoke_batch("smartDistribute",{"slideIndex":1,"shapeIndices":[1,2,3],"testMode":"position_noop"})
    assert not r["success"],r
    assert r["data"]["batch"]["completedCount"]==1 and state(r)[2]["left"]==30

@pytest.mark.parametrize("preset,effect",[("fadeIn",10),("flyIn",2),("wipe",22),("zoom",23),("bounce",26),("spin",61)])
def test_exact_animation_target_and_enum(invoke_batch,preset,effect):
    r=invoke_batch("addAnimationPreset",{"slideIndex":1,"shapeIndex":2,"preset":preset})
    assert r["success"],r
    assert r["mock"]["animations"]==[{"shape":2,"type":effect,"duration":0.5}]
    assert r["data"]["animationIndex"]==1 and r["mock"]["secondAnimations"]==0

@pytest.mark.parametrize("params,mode",[
    ({"preset":"unknown","shapeIndex":2},None),
    ({"preset":"zoom","shapeIndex":99},None),
    ({"preset":"zoom","shapeIndex":2},"anim_failure"),
    ({"preset":"zoom","shapeIndex":2},"anim_noop"),
    ({"preset":"zoom","shapeIndex":2},"anim_wrong_type"),
])
def test_animation_fail_closed(invoke_batch,params,mode):
    r=invoke_batch("addAnimationPreset",{"slideIndex":1,**params,"testMode":mode})
    assert not r["success"],r
    assert r["mock"]["secondAnimations"]==0

@pytest.mark.parametrize("params,mode",[
    ({"pivotTableName":"bad","pivotTableCell":"A1","addRowFields":["Region"]},None),
    ({"pivotTableName":"Pivot 1","addRowFields":["Region","missing"]},None),
    ({"pivotTableName":"Pivot 1","addRowFields":["Region"],"addColumnFields":["Region"]},None),
    ({"pivotTableName":"Pivot 1","addRowFields":["Region"],"addValueFields":[{"field":"Sales","aggregation":"BAD"}]},None),
    ({"pivotTableName":"Pivot 1","addRowFields":["Region"],"updateValueFields":[{"field":"Sales","aggregation":"MAX"}]},"pivot_ambiguous"),
    ({"pivotTableName":"Pivot 1","removeRowFields":["Region"]},None),
])
def test_pivot_full_preflight_no_writes(invoke_batch,params,mode):
    r=invoke_batch("updatePivotTable",{**params,"testMode":mode})
    assert not r["success"],r
    assert r["mock"]["orientation"]==[0,0,0] and r["mock"]["refreshCalls"]==0

def test_pivot_exact_cell_add_value_and_refresh(invoke_batch):
    r=invoke_batch("updatePivotTable",{"pivotTableCell":"A1","addRowFields":["Region"],"addValueFields":[{"field":"Sales","aggregation":"COUNT"}],"refresh":True})
    assert r["success"],r
    assert r["mock"]["orientation"]==[1,0,0]
    assert {x["name"] for x in r["mock"]["valueFields"]}=={"SUM of Sales","COUNT of Sales"}
    assert r["data"]["operations"][-1]["readbackVerified"] is False

def test_pivot_update_existing_data_field_then_remove_other(invoke_batch):
    r=invoke_batch("updatePivotTable",{"pivotTableName":"Pivot 1","updateValueFields":[{"field":"SUM of Sales","aggregation":"MAX"}],"removeValueFields":["COUNT of Sales"],"testMode":"pivot_ambiguous"})
    assert r["success"],r
    assert r["mock"]["valueFields"]==[{"name":"SUM of Sales","source":"Sales","func":-4136}]

@pytest.mark.parametrize("params,mode",[
    ({"addColumnFields":["Month"]},"pivot_orientation_noop"),({"addColumnFields":["Month"]},"pivot_orientation_fail"),
    ({"removeValueFields":["Sales"]},"pivot_remove_failure"),({"removeValueFields":["Sales"]},"pivot_remove_noop"),
    ({"updateValueFields":[{"field":"Sales","aggregation":"MAX"}]},"pivot_function_noop"),
    ({"addValueFields":[{"field":"Sales","aggregation":"MAX"}]},"pivot_add_noop"),
    ({"refresh":True},"refresh_false"),({"refresh":True},"refresh_fail"),
])
def test_pivot_failure_not_falsely_complete(invoke_batch,params,mode):
    r=invoke_batch("updatePivotTable",{"pivotTableName":"Pivot 1","addRowFields":["Region"],**params,"testMode":mode})
    assert not r["success"],r
    assert r["data"]["batch"]["completedCount"]==1 and r["mock"]["orientation"][0]==1

@pytest.mark.parametrize("mode,charts",[
    ("paste_fail",["Original"]),("export_missing",["Original"]),("export_corrupt",["Original"]),("export_false",["Original"]),
    ("cleanup_fail",["Original","Temporary"]),("cleanup_noop",["Original","Temporary"]),
    ("chart_wrong_id",["Original"]),("chart_add_after_fail",["Original","Temporary"]),
])
def test_export_failure_preserves_original_chart_no_output(invoke_batch,tmp_path,mode,charts):
    out=tmp_path/"test.png"
    r=invoke_batch("exportRangeAsImage",{"range":"A1:A2","outputPath":str(out),"testMode":mode})
    assert not r["success"],r
    assert r["mock"]["charts"]==charts and not out.exists()
    assert not list(tmp_path.glob(".pla-export-*"))

def test_export_success_staged_header_and_cleanup(invoke_batch,tmp_path):
    out=tmp_path/"test.png"
    r=invoke_batch("exportRangeAsImage",{"range":"A1:A2","outputPath":str(out)})
    assert r["success"],r
    assert r["data"]["headerVerified"] and not r["data"]["contentVerified"]
    assert r["mock"]["charts"]==["Original"] and out.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

def test_export_refuses_existing_output(invoke_batch,tmp_path):
    out=tmp_path/"test.png";out.write_bytes(b"existing")
    r=invoke_batch("exportRangeAsImage",{"range":"A1:A2","outputPath":str(out)})
    assert not r["success"],r
    assert out.read_bytes()==b"existing" and r["mock"]["copyCalls"]==0

@pytest.mark.parametrize("action,params",[
    ("getActivePresentation",{"testMode":"read_failure"}),
    ("getSlideInfo",{"slideIndex":1,"testMode":"read_failure"}),
    ("getTextBoxes",{"slideIndex":1,"testMode":"read_failure"}),
    ("findPptText",{"text":"foo","testMode":"read_failure"}),
    ("getTrackChangesStatus",{}),
    ("diagnoseFormula",{"cell":"A1"}),
])
def test_read_partial_warning_not_silent(invoke_batch,action,params):
    r=invoke_batch(action,params)
    assert r["success"],r
    assert r["complete"] is False and r["warnings"]
    if action=="getTrackChangesStatus":assert r["data"]["revisionCount"] is None

def test_warning_context_is_request_local(stack):
    node=shutil.which("node")
    ts=SOURCE / "wps-office-mcp/node_modules/typescript"
    if not node or not ts.exists():
        pytest.skip("Node or pinned source TypeScript dependencies unavailable")
    target=stack / "wps-office-mcp/src/client/office-target.ts"
    js=r'''
const assert=require('assert/strict'),fs=require('fs'),Module=require('module'),ts=require(process.argv[1]);
const file=process.argv[2],mod=new Module(file);
mod._compile(ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,file);
const api=mod.exports;
const delay=ms=>new Promise(r=>setTimeout(r,ms));
const run=(warning,ms)=>api.withOfficeTarget('wps_ppt_find_ppt_text',{},async()=>{
  await delay(ms);
  api.recordOfficeTarget({warnings:[warning,42],complete:false});
  await delay(20-ms);
  return {success:true,content:[{type:'text',text:'result'}]};
});
(async()=>{
  if(process.platform!=='win32')return;
  const [a,b]=await Promise.all([run('slide A failed',4),run('slide B failed',15)]);
  assert.match(a.content[1].text,/slide A failed/);
  assert.doesNotMatch(a.content[1].text,/slide B failed|42/);
  assert.match(b.content[1].text,/slide B failed/);
  assert.doesNotMatch(b.content[1].text,/slide A failed/);
  const c=await api.withOfficeTarget('wps_ppt_find_ppt_text',{},async()=>({success:true,content:[]}));
  assert.equal(c.content.length,0);
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result=subprocess.run([node,"-e",js,str(ts),str(target)],capture_output=True,text=True,timeout=15)
    assert result.returncode==0,result.stderr
