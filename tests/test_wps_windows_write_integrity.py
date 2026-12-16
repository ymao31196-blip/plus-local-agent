"""P7 Windows write integrity: synthetic COM fault injection, no real Office access."""
from pathlib import Path
import base64

import pytest
from test_wps_windows_bridge_contract import stack, powershell, _run

MOCKS = r'''
function Make-Items($items) {
    $col=[pscustomobject]@{Items=@($items);Count=@($items).Count}
    $col|Add-Member ScriptMethod Item {
        param($i)
        if($i -is [int]) {
            if($i -lt 1 -or $i -gt $this.Count){throw "Bad collection index"}
            return $this.Items[$i-1]
        }
        foreach($item in $this.Items){if($item.Name -eq $i){return $item}}
        throw "No collection item"
    }
    return $col
}
function Make-CleanCell($id,$val,$formula,$format) {
    $cell=[pscustomobject]@{Id=$id;Raw=$val;HasFormula=$formula;Fmt=$format;Writes=0;FormatWrites=0}
    $cell|Add-Member ScriptProperty NumberFormat {return $this.Fmt} {
        if($script:mode -eq 'format_fail' -and $this.Id -eq 6){throw "Injected date format failure"}
        if($script:mode -eq 'format_noop' -and $this.Id -eq 6){return}
        $this.Fmt=$args[0];$this.FormatWrites++
    }
    $cell|Add-Member ScriptProperty Value2 {return $this.Raw} {
        if($script:mode -eq 'trim_fail' -and $this.Id -eq 9){throw "Injected trim failure"}
        if($script:mode -eq 'trim_noop' -and $this.Id -eq 9){return}
        $v=$args[0]
        # Model Excel auto-conversion when not writing under literal text format.
        if($this.Fmt -ne '@' -and $v -is [string] -and $v -match '^\d+$'){$v=[int]$v}
        if($this.Fmt -ne '@' -and $v -is [string] -and $v.StartsWith('=')){$this.HasFormula=$true;$v=2}
        if($v -is [string] -and $v.Length -eq 0){$v=$null}
        $this.Raw=$v;$this.Writes++
    }
    return $cell
}
$script:cleanCells=@(
    (Make-CleanCell 1 0 $false 'General'),
    (Make-CleanCell 2 $false $false 'General'),
    (Make-CleanCell 3 '' $true 'General'),
    (Make-CleanCell 4 '  ' $false 'General'),
    (Make-CleanCell 5 $null $false 'General'),
    (Make-CleanCell 6 ([double]45293.5) $false 'm/d/yyyy h:mm'),
    (Make-CleanCell 7 12 $false 'General'),
    (Make-CleanCell 8 '  001  ' $false 'General'),
    (Make-CleanCell 9 ' =1+1 ' $false 'General'),
    (Make-CleanCell 10 '2024/01/02' $false '@'),
    (Make-CleanCell 11 ' x ' $true 'General'),
    (Make-CleanCell 12 0 $false 'yyyy/mm/dd')
)
$script:deletedRows=@()
$script:cleanRows=@()
foreach($cell in $script:cleanCells) {
    $cells=[pscustomobject]@{Cell=$cell}
    $cells|Add-Member ScriptMethod Item {param($r,$c);return $this.Cell}
    $row=[pscustomobject]@{Id=$cell.Id;Cells=$cells}
    $row|Add-Member ScriptMethod Delete {
        param($shift)
        if($shift -ne -4162){throw 'Unexpected shift direction'}
        if($script:mode -eq 'empty_delete_failure'){throw 'Injected row delete failure'}
        $script:deletedRows+= $this.Id
    }
    $script:cleanRows+=,$row
}
$rangeCells=[pscustomobject]@{Items=$script:cleanCells}
$rangeCells|Add-Member ScriptMethod Item {param($r,$c);if($c -ne 1){throw 'Unexpected column'};return $this.Items[$r-1]}
$cleanRange=[pscustomobject]@{Areas=@{Count=1};Parent=$null;MergeCells=$false;HasFormula=$null;Row=1;Column=1;Rows=(Make-Items $script:cleanRows);Columns=@{Count=1};Cells=$rangeCells;DuplicateCalls=0;DuplicateHeader=0}
$cleanRange|Add-Member ScriptMethod RemoveDuplicates {param($cols,$header);$this.DuplicateCalls++;$this.DuplicateHeader=$header}
function Make-Series($id) {
    $item=[pscustomobject]@{Id=$id;Labels=$true;LabelWrites=0;Format=$null}
    $item|Add-Member ScriptProperty HasDataLabels {return $this.Labels} {
        if($this.Id -eq 2 -and $script:mode -eq 'label_failure'){throw "Injected label failure"}
        if($this.Id -eq 2 -and $script:mode -eq 'label_noop'){return}
        $this.Labels=$args[0];$this.LabelWrites++
    }
    $color=[pscustomobject]@{Id=$id;Value=0}
    $color|Add-Member ScriptProperty RGB {return $this.Value} {
        if($this.Id -eq 2 -and $script:mode -eq 'color_noop'){return}
        $this.Value=$args[0]
    }
    $item.Format=@{Fill=@{ForeColor=$color}}
    return $item
}
$series1=Make-Series 1
$series2=Make-Series 2
$chart=[pscustomobject]@{HasTitle=$true;ChartTitle=@{Text='old'};ChartType=51;HasLegend=$true;Legend=@{Position=-4107};Series=(Make-Items @($series1,$series2));SourceWrites=0}
$chart|Add-Member ScriptMethod SeriesCollection {return $this.Series}
$chart|Add-Member ScriptMethod SetSourceData {param($range);$this.SourceWrites++;if($script:mode -eq 'source_failure'){throw 'Injected source failure'}}
$chartObj=[pscustomobject]@{Name='Chart 1';Chart=$chart}
$sheet=[pscustomobject]@{Name='First';UsedRange=@{Row=1;Column=1;Rows=@{Count=12};Columns=@{Count=1}};CleanRange=$cleanRange;Charts=(Make-Items @($chartObj))}
$cleanRange.Parent=$sheet
$sheet|Add-Member ScriptMethod Range {param($address);if($address -eq 'A1:A12'){return $this.CleanRange};throw 'Unknown range'}
$sheet|Add-Member ScriptMethod ChartObjects {return $this.Charts}
$book=[pscustomobject]@{Name='data.xlsx';FullName='C:\mock\data.xlsx';ActiveSheet=$sheet;Sheets=(Make-Items @($sheet))}
$script:x=[pscustomobject]@{Workbooks=(Make-Items @($book));ActiveWorkbook=$book}
function Get-WpsExcel {return $script:x}

function Make-Picture($id,$type,$z,$l,$t,$w,$h,$rotation) {
    $pic=[pscustomobject]@{Id=$id;Name="Picture $id";Type=$type;ZOrderPosition=$z;Left=$l;Top=$t;Width=$w;Height=$h;Rot=$rotation}
    $pic|Add-Member ScriptProperty Rotation {return $this.Rot} {
        if($this.Id -eq 3 -and $script:mode -eq 'rotation_noop'){return}
        if($this.Id -eq 3 -and $script:mode -eq 'rotation_failure'){throw 'Injected rotation failure'}
        $this.Rot=$args[0]
    }
    $pic|Add-Member ScriptMethod ZOrder {
        param($direction)
        if($direction -ne 3){throw 'Unexpected direction'}
        if($script:mode -eq 'z_noop'){return}
        $z=$this.ZOrderPosition
        $prev=$script:pictureList | Where-Object {$_.ZOrderPosition -eq ($z-1)}
        if($null -eq $prev){throw 'No preceding shape'}
        $prev.ZOrderPosition=$z;$this.ZOrderPosition=$z-1
    }
    $pic|Add-Member ScriptMethod Delete {
        if($this.Id -eq 1 -and $script:mode -eq 'delete_before_failure'){throw 'Injected old delete failure before mutation'}
        if($this.Id -eq 3 -and $script:mode -eq 'cleanup_failure'){throw 'Injected cleanup failure'}
        $pos=$this.ZOrderPosition
        $id=$this.Id
        $script:pictureList=@($script:pictureList|Where-Object {$_.Id -ne $id})
        foreach($item in $script:pictureList){if($item.ZOrderPosition -gt $pos){$item.ZOrderPosition--}}
        if($id -eq 1 -and $script:mode -eq 'delete_after_failure'){throw 'Injected old delete failure after mutation'}
    }
    return $pic
}
$old=Make-Picture 1 13 1 10 20 100 80 30
$other=Make-Picture 2 1 2 0 0 20 20 0
$script:pictureList=@($old,$other)
$script:addCalls=0
$shapes=[pscustomobject]@{}
$shapes|Add-Member ScriptProperty Count {return $script:pictureList.Count}
$shapes|Add-Member ScriptMethod Item {param($i);return @($script:pictureList|Sort-Object ZOrderPosition)[$i-1]}
$shapes|Add-Member ScriptMethod AddPicture {
    param($path,$link,$save,$l,$t,$w,$h)
    $script:addCalls++
    if($script:mode -eq 'insert_failure'){throw 'Injected insertion failure'}
    if($script:mode -eq 'wrong_identity'){return $script:pictureList[1]}
    if($script:mode -in @('geometry_noop','cleanup_failure')){$w+=5}
    $new=Make-Picture 3 13 ($script:pictureList.Count+1) $l $t $w $h 0
    $script:pictureList+=,$new
    if($script:mode -eq 'insert_after_failure'){throw 'Injected failure after insertion'}
    if($script:mode -eq 'wrong_identity_after'){return $script:pictureList[1]}
    return $new
}
$slide=[pscustomobject]@{Shapes=$shapes}
$pres=[pscustomobject]@{Name='slides.pptx';FullName='C:\mock\slides.pptx';Slides=(Make-Items @($slide))}
$script:ppt=[pscustomobject]@{Presentations=(Make-Items @($pres));ActivePresentation=$pres}
function Get-WpsPpt {return $script:ppt}
'''
SETUP = r'''    $script:mode=$p.testMode
    switch($script:mode) {
        'small_range' {$sheet.UsedRange.Rows.Count=13}
        'adjacent_data' {$sheet.UsedRange.Columns.Count=2}
        'wrong_owner' {$cleanRange.Parent=[pscustomobject]@{Name='Other'}}
        'merged' {$cleanRange.MergeCells=$true}
        'values_only' {$cleanRange.HasFormula=$false;foreach($cell in $script:cleanCells){$cell.HasFormula=$false}}
        'hidden_legend' {$chart.HasLegend=$false}
        'nonpicture' {$old.Type=1}
        'duplicate_ids' {$other.Id=1}
    }
'''
STATE = r'''    $script:BridgeResponse.mock=@{
        cells=@($script:cleanCells|ForEach-Object {@{id=$_.Id;value=$_.Raw;formula=$_.HasFormula;format=$_.Fmt;writes=$_.Writes;formatWrites=$_.FormatWrites}})
        deletedRows=@($script:deletedRows);duplicateCalls=$cleanRange.DuplicateCalls;duplicateHeader=$cleanRange.DuplicateHeader
        chartTitle=$chart.ChartTitle.Text;hasTitle=$chart.HasTitle;chartType=$chart.ChartType;hasLegend=$chart.HasLegend;legendPosition=$chart.Legend.Position
        labels=@($series1.Labels,$series2.Labels);labelWrites=@($series1.LabelWrites,$series2.LabelWrites);colors=@($series1.Format.Fill.ForeColor.RGB,$series2.Format.Fill.ForeColor.RGB);sourceWrites=$chart.SourceWrites
        pictures=@($script:pictureList|Sort-Object ZOrderPosition|ForEach-Object {@{id=$_.Id;z=$_.ZOrderPosition;left=$_.Left;top=$_.Top;width=$_.Width;height=$_.Height;rotation=$_.Rot}});addCalls=$script:addCalls
    }
'''

@pytest.fixture(scope="module")
def integrity_script(stack,tmp_path_factory):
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
    dest=tmp_path_factory.mktemp("p7-mock")/"bridge.ps1"
    dest.write_text(source,encoding="utf-8-sig")
    return dest

@pytest.fixture
def invoke_integrity(powershell,integrity_script):
    return lambda action,params: _run(powershell,integrity_script,action,params,stdin=True)

@pytest.fixture
def image_path(tmp_path):
    path=tmp_path/"replacement.png"
    path.write_bytes(base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+X2ioAAAAASUVORK5CYII="))
    return path

@pytest.mark.parametrize("operations,mode", [
    (["trim","bogus"],None),([],None),("trim",None),(["trim"],"merged"),(["trim"],"wrong_owner"),
    (["trim","remove_empty_rows"],"small_range"),(["trim","remove_empty_rows"],"adjacent_data"),
    (["trim","remove_duplicates"],None),
])
def test_clean_preflight_rejects_before_any_write(invoke_integrity,operations,mode):
    result=invoke_integrity("cleanData",{"range":"A1:A12","operations":operations,"testMode":mode})
    assert not result["success"],result
    assert all(c["writes"]==c["formatWrites"]==0 for c in result["mock"]["cells"])
    assert result["mock"]["deletedRows"]==[] and result["mock"]["duplicateCalls"]==0


def cells(result):
    return {c["id"]:c for c in result["mock"]["cells"]}


def test_clean_trim_preserves_literal_types_formulas_and_formats(invoke_integrity):
    result=invoke_integrity("cleanData", {"range":"A1:A12","operations":["trim"]})
    assert result["success"],result
    c=cells(result)
    assert type(c[1]["value"]) is int and c[1]["value"]==0
    assert c[2]["value"] is False
    assert c[3]["formula"] and c[3]["writes"]==0
    assert c[6]["value"]==45293.5 and c[6]["format"]=="m/d/yyyy h:mm"
    assert c[8]["value"]=="001" and c[8]["format"]=="General"
    assert c[9]["value"]=="=1+1" and not c[9]["formula"]
    assert c[11]["value"]==" x " and c[11]["formula"]
    assert result["data"]["operations"][0]["changedCount"]==3
    assert result["data"]["operations"][0]["readbackVerified"]


def test_clean_date_formats_only_date_cells_without_value_conversion(invoke_integrity):
    result=invoke_integrity("cleanData", {"range":"A1:A12","operations":["unify_date"]})
    assert result["success"],result
    c=cells(result)
    assert c[6]["value"]==45293.5 and c[6]["format"]=="yyyy-mm-dd" and c[6]["writes"]==0
    assert c[12]["value"]==0 and c[12]["format"]=="yyyy-mm-dd"
    assert c[1]["value"]==0 and c[1]["format"]=="General"
    assert c[2]["value"] is False and c[7]["value"]==12
    assert c[10]["value"]=="2024/01/02" and c[10]["format"]=="@"
    assert result["data"]["operations"][0]["changedCount"]==2


def test_clean_empty_rows_only_true_blank(invoke_integrity):
    result=invoke_integrity("cleanData",{"range":"A1:A12","operations":["remove_empty_rows"]})
    assert result["success"],result
    assert result["mock"]["deletedRows"]==[5]
    assert not result["data"]["operations"][0]["readbackVerified"]


def test_clean_duplicates_values_only_acknowledges_without_false_count(invoke_integrity):
    result=invoke_integrity("cleanData",{"range":"A1:A12","operations":["remove_duplicates"],"testMode":"values_only"})
    assert result["success"],result
    assert result["mock"]["duplicateCalls"]==1 and result["mock"]["duplicateHeader"]==1
    assert result["data"]["operations"][0]["changedCount"] is None
    assert not result["data"]["operations"][0]["readbackVerified"]


@pytest.mark.parametrize("mode,op", [("trim_fail","trim"),("trim_noop","trim"),("format_fail","unify_date"),("format_noop","unify_date"),("empty_delete_failure","remove_empty_rows")])
def test_clean_write_failure_reports_uncertain_state_not_success(invoke_integrity,mode,op):
    result=invoke_integrity("cleanData",{"range":"A1:A12","operations":[op],"testMode":mode})
    assert not result["success"],result
    assert result["data"]["failedOperation"]==op and result["data"]["writeAttempted"]
    assert "inspect before retry" in result["error"]
    if op=="trim":
        assert cells(result)[8]["value"]=="001"
        assert cells(result)[9]["format"]=="General"


def test_clean_multiple_ops_reports_completed_before_failure(invoke_integrity):
    result=invoke_integrity("cleanData",{"range":"A1:A12","operations":["trim","unify_date","remove_empty_rows"],"testMode":"format_fail"})
    assert not result["success"],result
    assert result["data"]["completedOperations"]==["trim"]
    assert result["mock"]["deletedRows"]==[]


@pytest.mark.parametrize("params,mode", [
    ({"chartName":"missing","title":"new"},None),
    ({"chartName":"Chart 1","chartIndex":1,"title":"new"},None),
    ({"chartIndex":0,"title":"new"},None),
    ({"chartIndex":1.5,"title":"new"},None),
    ({"chartIndex":1},None),
    ({"chartIndex":1,"title":"new","legendPosition":"invalid"},None),
    ({"chartIndex":1,"title":"new","showLegend":False,"legendPosition":"top"},None),
    ({"chartIndex":1,"title":"new","legendPosition":"top"},"hidden_legend"),
    ({"chartIndex":1,"title":"new","colors":["#abc","bad"]},None),
    ({"chartIndex":1,"title":"new","colors":["#fff","#abc","#123"]},None),
    ({"chartIndex":1,"title":"new","dataRange":"Other!A1:A12"},None),
    ({"chartIndex":1,"title":"new","dataRange":"A1:A12"},"wrong_owner"),
    ({"chartIndex":1,"title":"new","showDataLabels":"false"},None),
    ({"chartIndex":1,"title":"new","chartType":999},None),
])
def test_chart_preflight_no_partial_writes_for_invalid_requests(invoke_integrity,params,mode):
    result=invoke_integrity("updateChart",{**params,"testMode":mode})
    assert not result["success"],result
    m=result["mock"]
    assert m["chartTitle"]=="old" and m["chartType"]==51 and m["labelWrites"]==[0,0] and m["sourceWrites"]==0 and m["colors"]==[0,0]


def test_chart_updates_and_verifies_each_requested_property(invoke_integrity):
    result=invoke_integrity("updateChart",{"chartName":"Chart 1","title":"new","chartType":4,"showLegend":True,"legendPosition":"top","showDataLabels":False,"colors":["#f00","#0000ff"],"dataRange":"A1:A12"})
    assert result["success"],result
    m=result["mock"]; d=result["data"]
    assert m["chartTitle"]=="new" and m["chartType"]==4 and m["legendPosition"]==-4160
    assert m["labels"]==[False,False] and m["colors"]==[255,16711680]
    assert d["unverifiedProperties"]==["dataRange"]
    assert set(d["verifiedProperties"])=={"title","chartType","showLegend","legendPosition","showDataLabels","colors"}


@pytest.mark.parametrize("mode,stage", [("label_failure","showDataLabels"),("label_noop","showDataLabels"),("color_noop","colors"),("source_failure","dataRange")])
def test_chart_partial_failure_not_reported_as_success(invoke_integrity,mode,stage):
    p={"chartIndex":1,"title":"new","testMode":mode}
    if stage=="showDataLabels":p["showDataLabels"]=False
    elif stage=="colors":p["colors"]=["#f00","#0f0"]
    else:p["dataRange"]="A1:A12"
    result=invoke_integrity("updateChart",p)
    assert not result["success"],result
    assert result["data"]["failedProperty"]==stage and result["data"]["writeAttempted"]
    assert "inspect before retry" in result["error"]
    if stage=="showDataLabels":
        assert result["mock"]["labels"]==[False,True]
    if stage!="dataRange":
        assert result["data"]["updatedProperties"]==["title"]


@pytest.mark.parametrize("params,mode", [
    ({"shapeIndex":2},None),({"shapeIndex":1},"nonpicture"),({"shapeIndex":0},None),
    ({"name":"missing"},None),({"name":"Picture 1","shapeIndex":1},None),
    ({"shapeIndex":1,"slideIndex":2},None),({"shapeIndex":1,"path":"not-absolute.png"},None),
])
def test_picture_rejects_invalid_before_insertion(invoke_integrity,image_path,params,mode):
    result=invoke_integrity("replacePptImage",{"slideIndex":1,"path":str(image_path),**params,"testMode":mode})
    assert not result["success"],result
    assert result["mock"]["addCalls"]==0
    assert [x["id"] for x in result["mock"]["pictures"]]==[1,2]


def test_picture_success_preserves_geometry_and_z_order(invoke_integrity,image_path):
    result=invoke_integrity("replacePptImage",{"slideIndex":1,"name":"Picture 1","path":str(image_path)})
    assert result["success"],result
    p=result["mock"]["pictures"]
    assert [x["id"] for x in p]==[3,2] and p[0]=={"id":3,"z":1,"left":10,"top":20,"width":100,"height":80,"rotation":30}
    assert result["data"]["layoutVerified"]


@pytest.mark.parametrize("mode,ids,stage", [
    ("insert_failure",[1,2],"insert"),
    ("insert_after_failure",[1,2,3],"insert"),
    ("wrong_identity",[1,2],"insert"),
    ("wrong_identity_after",[1,2,3],"insert"),
    ("geometry_noop",[1,2],"layout"),
    ("rotation_noop",[1,2],"layout"),
    ("rotation_failure",[1,2],"layout"),
    ("z_noop",[1,2],"layout"),
    ("delete_before_failure",[1,2],"deleteOriginal"),
    ("delete_after_failure",[3,2],"deleteOriginal"),
    ("cleanup_failure",[1,2,3],"layout"),
])
def test_picture_failure_never_deletes_both_versions(invoke_integrity,image_path,mode,ids,stage):
    result=invoke_integrity("replacePptImage",{"slideIndex":1,"shapeIndex":1,"path":str(image_path),"testMode":mode})
    assert not result["success"],result
    assert result["data"]["failedStage"]==stage
    assert [x["id"] for x in result["mock"]["pictures"]]==ids
    if mode=="delete_after_failure":
        assert "replacement retained" in result["data"]["recovery"]
    elif mode=="cleanup_failure":
        assert "could not be verified" in result["data"]["recovery"]
    elif stage=="layout" or mode=="delete_before_failure":
        assert "original retained; staged replacement absent (verified)" in result["data"]["recovery"]

def test_picture_duplicate_original_identifiers_reject_before_insert(invoke_integrity,image_path):
    result=invoke_integrity("replacePptImage",{"slideIndex":1,"shapeIndex":1,"path":str(image_path),"testMode":"duplicate_ids"})
    assert not result["success"],result
    assert result["mock"]["addCalls"]==0

def test_chart_explicit_false_and_empty_title_are_not_ignored(invoke_integrity):
    result=invoke_integrity("updateChart",{"chartIndex":1,"title":"","showLegend":False,"showDataLabels":False})
    assert result["success"],result
    assert result["mock"]["hasTitle"] is False and result["mock"]["hasLegend"] is False
    assert result["mock"]["labels"]==[False,False]
