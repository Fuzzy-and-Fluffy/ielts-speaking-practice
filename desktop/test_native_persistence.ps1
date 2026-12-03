param(
    [Parameter(Mandatory=$true)][string]$Payload,
    [Parameter(Mandatory=$true)][string]$PreviousPayload,
    [Parameter(Mandatory=$true)][string]$ExpectedVersion,
    [string]$Screenshot
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$exe = Get-Item -LiteralPath (Join-Path $Payload 'IELTS-Speaking-Practice.exe')
if($exe.VersionInfo.FileVersion -ne "$ExpectedVersion.0"){throw "Unexpected candidate version"}
$fixture = Join-Path ([IO.Path]::GetTempPath()) ("speaking-native-smoke-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $fixture | Out-Null
$profile = Join-Path $fixture 'Local/IELTS Speaking Workbench'
function Start-Fixture($file,$arguments,$directory,$redirect=$false){
    $info=[Diagnostics.ProcessStartInfo]::new($file,$arguments)
    $info.WorkingDirectory=$directory
    $info.UseShellExecute=$false
    $info.CreateNoWindow=$true
    $info.RedirectStandardOutput=$redirect
    foreach($name in @('USERPROFILE','HOME','LOCALAPPDATA','APPDATA')){
        $info.EnvironmentVariables[$name] = $(if($name -eq 'LOCALAPPDATA'){Join-Path $fixture 'Local'} else {$fixture})
    }
    foreach($name in @('SPEAKING_WORKBENCH_RECORDINGS_DIR','SPEAKING_WORKBENCH_BANK_DIR','IELTS_DESKTOP_TOKEN','OPENAI_API_KEY','WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS','WEBVIEW2_USER_DATA_FOLDER')){
        $info.EnvironmentVariables.Remove($name)
    }
    return [Diagnostics.Process]::Start($info)
}
function ByProp($root,$prop,$value){
    return $root.FindFirst([Windows.Automation.TreeScope]::Descendants,
        [Windows.Automation.PropertyCondition]::new($prop,$value))
}
function Id($name){return ByProp $window ([Windows.Automation.AutomationElement]::AutomationIdProperty) $name}
function Name($name){return ByProp $window ([Windows.Automation.AutomationElement]::NameProperty) $name}
function Wait-For($description,[scriptblock]$probe){
    $until=[DateTime]::UtcNow.AddSeconds(45)
    do {try {$result=& $probe;if($result){return $result}}catch [Windows.Automation.ElementNotAvailableException]{}
        Start-Sleep -Milliseconds 250
    } while([DateTime]::UtcNow -lt $until)
    throw "Timed out waiting for $description"
}
function Select-Option($id,$label){
    $item=Id $id
    if(!$item){throw "Missing select control $id"}
    $expand=$item.GetCurrentPattern([Windows.Automation.ExpandCollapsePattern]::Pattern)
    $expand.Expand()
    $choice=Wait-For "$id option $label" {ByProp $item ([Windows.Automation.AutomationElement]::NameProperty) $label}
    $choice.GetCurrentPattern([Windows.Automation.SelectionItemPattern]::Pattern).Select()
}
$native=$null;$old=$null
try {
    $old=Start-Fixture (Join-Path $PreviousPayload 'runtime/python.exe') '-B -u -X utf8 serve_examiner.py --port 0' $PreviousPayload $true
    $line=$old.StandardOutput.ReadLineAsync()
    if(!$line.Wait(30000)){throw 'Legacy fixture service failed to start'}
    $url=$line.Result.Trim()
    if($url -notmatch '^http://localhost:[0-9]+/$'){throw 'Invalid legacy service address'}
    $headers=@{Origin=$url.TrimEnd('/')}
    $encoded=(Invoke-WebRequest -UseBasicParsing ($url+'studio-bank.js') -TimeoutSec 30).Content
    $data=($encoded -replace '^const BANK = JSON.parse\(','' -replace '\);\s*$','') | ConvertFrom-Json
    $bank=$data | ConvertFrom-Json
    $cue=$bank.cards[0].prompt
    if(!$cue){throw 'No legacy cue card'}
    $request=@{part=2; prepared=$true;texts=@($cue)} | ConvertTo-Json -Compress
    $receipt=Invoke-RestMethod ($url+'api/practice-history') -Headers $headers -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($request))
    if(!$receipt.ok){throw 'Legacy preparation write failed'}
    $saved=Invoke-RestMethod ($url+'api/practice-history') -Headers $headers -Method Post -ContentType 'application/json' -Body '{}'
    if($saved.prepared.text -notcontains $cue){throw 'Legacy preparation readback failed'}
    $old.Kill();$old.WaitForExit();$old.Dispose();$old=$null
    foreach($round in 1,2){
        $native=Start-Fixture $exe.FullName '' $Payload
        $handle=Wait-For 'native main window' {$native.Refresh();if($native.HasExited){throw 'Desktop app exited'};if($native.MainWindowHandle -ne 0){$native.MainWindowHandle}}
        $window=[Windows.Automation.AutomationElement]::FromHandle($handle)
        $tab=Wait-For 'rendered library' {Id 'tab-library'}
        if($window.Current.Name -notlike 'IELTS Speaking Practice*'){throw 'Wrong native window'}
        if($round -eq 1){
            $null=Wait-For 'initial Chinese UI' {(Id 'tab-library').Current.Name -match '题库'}
            Select-Option 'language' 'English'
            $null=Wait-For 'explicit English setting' {(Test-Path "$profile/appearance.txt") -and ((Get-Content -LiteralPath "$profile/appearance.txt") -contains 'lang=en')}
            Select-Option 'language' '中文'
            $null=Wait-For 'saved language setting' {(Test-Path "$profile/appearance.txt") -and ((Get-Content -LiteralPath "$profile/appearance.txt") -contains 'lang=zh')}
        }
        $null=Wait-For 'Chinese library' {(Id 'tab-library').Current.Name -match '题库'}
        $part=Id 'library-part2'
        $action=$null
        if($part.TryGetCurrentPattern([Windows.Automation.InvokePattern]::Pattern,[ref]$action)){$action.Invoke()}
        elseif($part.TryGetCurrentPattern([Windows.Automation.TogglePattern]::Pattern,[ref]$action)){$action.Toggle()}
        else {$part.GetCurrentPattern([Windows.Automation.SelectionItemPattern]::Pattern).Select()}
        $other=$bank.cards[1].prompt
        $null=Wait-For 'unfiltered control cue' {Name $other}
        Select-Option 'practice-filter' '已准备 · 未模考'
        $null=Wait-For 'legacy prepared cue in filtered native library' {Name $cue}
        $null=Wait-For 'unprepared control cue to disappear' {!(Name $other)}
        if($round -eq 2 -and $Screenshot){
            Add-Type -AssemblyName System.Drawing
            Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public static class WindowCapture { [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr handle, IntPtr dc, uint flags); }'
            $rect=$window.Current.BoundingRectangle
            $bitmap=[Drawing.Bitmap]::new([int]$rect.Width,[int]$rect.Height)
            try {
                $graphics=[Drawing.Graphics]::FromImage($bitmap)
                try {$dc=$graphics.GetHdc()
                    try {if(![WindowCapture]::PrintWindow($handle,$dc,2)){throw 'Could not capture the fixture window'}}
                    finally {$graphics.ReleaseHdc($dc)}
                } finally {$graphics.Dispose()}
                $bitmap.Save($Screenshot,[Drawing.Imaging.ImageFormat]::Png)
            } finally {$bitmap.Dispose()}
        }
        if(!$native.CloseMainWindow() -or !$native.WaitForExit(15000)){throw 'Native app failed to close cleanly'}
        if($native.ExitCode -ne 0){throw 'Native launcher returned an error'}
        $native.Dispose();$native=$null
    }
    Write-Output "PASS $ExpectedVersion. Two native launches rendered the legacy prepared cue and the native language preference survived a clean restart."
} catch {
    Write-Warning $_.Exception.Message
    throw
} finally {
    foreach($proc in @($native,$old)){if($null -ne $proc){try {if(!$proc.HasExited){
        if(!$proc.CloseMainWindow() -or !$proc.WaitForExit(5000)){$proc.Kill();$proc.WaitForExit()}
    }} finally{$proc.Dispose()}}}
    $resolved=[IO.Path]::GetFullPath($fixture)
    if(![string]::Equals([IO.Path]::GetDirectoryName($resolved),[IO.Path]::GetTempPath().TrimEnd('\'),[StringComparison]::OrdinalIgnoreCase) -or [IO.Path]::GetFileName($resolved) -notmatch '^speaking-native-smoke-[a-f0-9]{32}$'){throw 'Unexpected fixture root'}
    # Allow WebView2 to finish writing its isolated profile after the parent window closes.
    for($i=0;$i -lt 60;$i++){try {Remove-Item -LiteralPath $resolved -Force -Recurse -ErrorAction Stop;break}catch {if($i -eq 59){throw};Start-Sleep -Milliseconds 500}}
}
