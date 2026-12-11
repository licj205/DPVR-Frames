
param(
  [Parameter(Mandatory=$true)][string]$Source,
  [Parameter(Mandatory=$true)][string]$CasesJson,
  [Parameter(Mandatory=$true)][string]$Out,
  [ValidateSet('full','smoke')][string]$Layout = 'full',
  [string]$Fill = 'none'
)
# 追加用例行到 Excel 副本，格式照抄末行，换行交给 Excel 原生保存。
# full:  A-I = 编号/优先级/一级/二级/三级/标题/前提/步骤/预期
# smoke: A-J = 编号/自动化编号(空)/优先级/一级/二级/三级/标题/前提/步骤/预期
$ErrorActionPreference = 'Stop'
if ((Resolve-Path $Source).Path -eq (Resolve-Path $Out -ErrorAction SilentlyContinue).Path) {
  throw 'Out 不能等于 Source，先输出副本再覆盖原表'
}
Copy-Item $Source $Out -Force
$cases = Get-Content $CasesJson -Raw -Encoding UTF8 | ConvertFrom-Json
$excel = New-Object -ComObject Excel.Application
$excel.Visible = $false
$excel.DisplayAlerts = $false
$added = @()
try {
  $wb = $excel.Workbooks.Open((Resolve-Path $Out).Path)
  foreach ($sheet in ($cases.sheet | Select-Object -Unique)) {
    $ws = $wb.Worksheets.Item($sheet)
    $last = $ws.Cells($ws.Rows.Count, 1).End(-4162).Row
    foreach ($item in ($cases | Where-Object { $_.sheet -eq $sheet })) {
      $r = $last + 1
      $ws.Rows($last).Copy() | Out-Null
      $ws.Rows($r).PasteSpecial(-4122) | Out-Null   # xlPasteFormats
      $excel.CutCopyMode = 0
      if ($Layout -eq 'smoke') {
        $vals = @($item.id, '', $item.priority, $item.l1, $item.l2, $item.l3,
                  $item.title, $item.pre, $item.steps, $item.expect)
        $lastCol = 14
      } else {
        $vals = @($item.id, $item.priority, $item.l1, $item.l2, $item.l3,
                  $item.title, $item.pre, $item.steps, $item.expect)
        $lastCol = 16
      }
      for ($i = 0; $i -lt $vals.Count; $i++) {
        $ws.Cells($r, $i + 1).Value2 = [string]$vals[$i]
      }
      $range = $ws.Range($ws.Cells($r, 1), $ws.Cells($r, $lastCol))
      $range.WrapText = $true
      if ($Fill -eq 'none') {
        $range.Interior.Pattern = -4142                 # xlNone
      } else {
        $hex = $Fill.TrimStart('#')
        $red = [Convert]::ToInt32($hex.Substring(0,2),16)
        $green = [Convert]::ToInt32($hex.Substring(2,2),16)
        $blue = [Convert]::ToInt32($hex.Substring(4,2),16)
        $range.Interior.Color = $red + $green * 256 + $blue * 65536
      }
      $range.Font.ColorIndex = -4105                     # xlAutomatic
      $ws.Rows($r).EntireRow.AutoFit() | Out-Null
      $added += ('{0} {1}' -f $sheet, $item.id)
      $last = $r
    }
  }
  $wb.Save()
  $wb.Close($false)
} finally {
  $excel.Quit()
  [System.Runtime.Interopservices.Marshal]::ReleaseComObject($excel) | Out-Null
}
$added
