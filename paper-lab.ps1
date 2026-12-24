# 모의 실험실 프로세스(retest·lasthour·gaptqqq·regime·gaporb·krlev·krgap1·krsurge) 시작/정지/재시작. 실전 봇(state\*.pid)은 건드리지 않는다.
#   .\paper-lab.ps1 start|stop|restart [이름...]     (이름 생략 = retest lasthour gaptqqq regime gaporb krlev krgap1 krsurge; kr* = 국장 krtrade)
param([Parameter(Mandatory)][ValidateSet('start', 'stop', 'restart')][string]$Action, [string[]]$Names = @('retest', 'lasthour', 'gaptqqq', 'regime', 'gaporb', 'krlev', 'krgap1', 'krsurge'))
$root = $PSScriptRoot
function Kill-Tree($id) { Get-CimInstance Win32_Process -Filter "ParentProcessId=$id" | ForEach-Object { Kill-Tree $_.ProcessId }; Stop-Process -Id $id -Force -ErrorAction SilentlyContinue }
function Get-Cmd($n) { if ($n -like 'kr*') { 'krtrade' } else { 'daytrade' } }
function Stop-Paper($n) {
    $f = Join-Path $root "state-paper\$n\$(Get-Cmd $n).pid"
    if (-not (Test-Path $f)) { "[$n] 실행 중 아님"; return }
    $id = [int](Get-Content $f)
    $c = (Get-CimInstance Win32_Process -Filter "ProcessId=$id" -ErrorAction SilentlyContinue).CommandLine
    if ($c -and $c -match 'laoer' -and $c -match 'paper-lab') { Kill-Tree $id; "[$n] 멈춤 (PID $id)" } else { "[$n] PID $id 는 모의 프로세스가 아님 (pid 파일만 지움)" }
    Remove-Item $f -ErrorAction SilentlyContinue
}
function Start-Paper($n) {
    Stop-Paper $n | Out-Null
    $dir = Join-Path $root "state-paper\$n"
    New-Item -ItemType Directory -Force $dir | Out-Null
    $py = if (Get-Command py -ErrorAction SilentlyContinue) { @('py', '-3') } else { @('python') }
    $a = @($py[1..9]) + @('-m', 'laoer', '-c', "paper-lab\$n.toml", (Get-Cmd $n)) | Where-Object { $_ }
    $p = Start-Process -FilePath $py[0] -ArgumentList $a -WorkingDirectory $root -WindowStyle Hidden -PassThru
    Set-Content -Path (Join-Path $dir "$(Get-Cmd $n).pid") -Value $p.Id
    "[$n] 시작 (PID $($p.Id)). 로그: state-paper\$n\$(Get-Cmd $n).log"
}
foreach ($n in $Names) {
    if ($n -notmatch '^[a-z0-9_-]+$' -or -not (Test-Path (Join-Path $root "paper-lab\$n.toml"))) { "[$n] paper-lab\$n.toml 없음"; continue }
    if ($Action -in 'stop', 'restart') { Stop-Paper $n }
    if ($Action -in 'start', 'restart') { Start-Paper $n }
}
