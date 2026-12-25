# 서버 PC 자동 배포: GitHub main 에 새 커밋이 있고 그 커밋의 "tests" 검사가 성공했으면 가져와서 봇을 다시 켠다.
# 작업 스케줄러가 5분마다 부른다 (auto-deploy-on.cmd 로 등록, auto-deploy-off.cmd 로 해제). 기록: state\deploy.log
#
# 가져오지 않거나 미루는 경우:
#   - 로컬에 커밋 안 된 수정이 있거나 main 이 앞으로만 가는(fast-forward) 변경이 아님
#   - 매매 시간대 (Test-BusyTime): 국장 08:55~09:15·15:10~15:25, 미장 개장·TECL 주문 22:25~22:55(서머타임)·23:25~23:55(평소),
#     미장 정리·마감 04:50~06:05
#   - 단타(미장·국장)가 포지션·진입 주문을 들고 있음 (끝난 뒤 다음 확인 때)
#   - GitHub 테스트가 아직 안 끝났거나 실패 (실패는 커밋마다 한 번 알림)
#   - 한 번 점검 실패로 되돌린 커밋 (main 이 더 나아가면 다시 봄)
# 화면(index.html)·문서·.github 만 바뀌면 가져오기만 하고 봇은 그대로 둔다.
# 가져온 뒤 점검(가져오기·설정 읽기, 네트워크 없이)이 실패하면 이전 커밋으로 되돌리고 알린다.
# 가져온 뒤 재시작 전에 멈췄으면 (절전 등) 다음 번에 재시작부터 한다.
# GitHub 와 30분 넘게 못 맞추고 있으면 알림 (안 풀리면 24시간마다 한 번). 매매 시간대·단타 포지션으로 미루는 건 막힘이 아님.

$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8   # git·python 출력(한글)을 UTF-8 로 읽기
$root = $PSScriptRoot
Set-Location $root
$state = Join-Path $root 'state'
if (-not (Test-Path $state)) { New-Item -ItemType Directory $state | Out-Null }
$log = Join-Path $state 'deploy.log'
$pending = Join-Path $state 'deploy-pending.txt'    # 가져왔지만 아직 재시작 확인 전인 커밋
$rolled = Join-Path $state 'deploy-rolledback.txt'  # 점검 실패로 되돌린 커밋
function Write-Log($m) { Add-Content -Path $log -Value ("{0} {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m) -Encoding UTF8 }
function Send-Note($m, $level = 'info') { & py -3 -m laoer notify $m --level $level *> $null }
function Read-Text($f) { if (Test-Path $f) { (Get-Content $f -Raw).Trim() } else { '' } }
$stuck = Join-Path $state 'deploy-stuck.txt'        # 처음 막힌 시각|마지막 알림 시각
function Set-Stuck($why, $now = (Get-Date)) {
    $since, $told = (Read-Text $stuck) -split '\|'
    if (-not $since) { $since = $now.ToString('s') }
    $min = [int]($now - [datetime]$since).TotalMinutes
    if ($min -ge 30 -and (-not $told -or ($now - [datetime]$told).TotalHours -ge 24)) {
        Send-Note "[배포] 자동 배포가 ${min}분째 막힘: $why`n새 코드가 서버에 안 들어옵니다. state\deploy.log 를 확인해 주세요" 'warn'
        $told = $now.ToString('s')
    }
    Set-Content -Path $stuck -Value "$since|$told"
}
function Clear-Stuck { Remove-Item $stuck -ErrorAction SilentlyContinue }

function Test-BotAlive {
    $f = Join-Path $state 'bot.pid'
    if (-not (Test-Path $f)) { return $false }
    $id = [int](Get-Content $f -Raw).Trim()
    return [bool](Get-Process -Id $id -ErrorAction SilentlyContinue)
}

function Test-ProcAlive($name) {   # state\<name>.pid 의 프로세스가 살아 있고 그 명령줄인지 (pid 재사용 구분)
    $f = Join-Path $state "$name.pid"
    if (-not (Test-Path $f)) { return $false }
    $id = [int](Get-Content $f -Raw).Trim()
    $c = (Get-CimInstance Win32_Process -Filter "ProcessId=$id" -ErrorAction SilentlyContinue).CommandLine
    return [bool]($c -and $c -match 'laoer' -and $c -match $name)
}

# 재시작하면 안 되는 매매 시간대인가 (서버 시각 = 한국 시각, 양 끝 분 포함). 미장은 서머타임·평소 두 시각을 늘 다 피한다.
function Test-BusyTime([datetime]$now) {
    $t = '{0:00}:{1:00}' -f $now.Hour, $now.Minute
    foreach ($w in @('08:55', '09:15'), @('15:10', '15:25'), @('22:25', '22:55'), @('23:25', '23:55'), @('04:50', '06:05')) {
        if ($t -ge $w[0] -and $t -le $w[1]) { return $true }
    }
    return $false
}

# 국장 단타가 포지션을 들고 있거나 아직 확정 못 한 매수 주문(live_entry)이 있나
function Test-KrBusy($doc) { return [bool](@($doc.positions).Count -gt 0 -or $doc.live_entry) }

# 모의 실험실: 실전 재시작 뒤, 지금 돌고 있는 모의(state-paper\<이름>\daytrade.pid, 국장은 krtrade.pid)만 새 코드로 다시 켠다.
# 일부러 멈춘 모의는 그대로 둔다. 실패해도 실전 재시작 결과·알림에는 영향 없음 (기록만).
function Restart-Paper {
    try {
        foreach ($n in 'retest', 'lasthour', 'gaptqqq', 'regime', 'gaporb', 'krlev', 'krgap1', 'krsurge') {
            $f = Join-Path $root "state-paper\$n\$(if ($n -like 'kr*') { 'krtrade' } else { 'daytrade' }).pid"
            if (-not (Test-Path $f)) { continue }
            $id = [int](Get-Content $f -Raw).Trim()
            $c = (Get-CimInstance Win32_Process -Filter "ProcessId=$id" -ErrorAction SilentlyContinue).CommandLine
            if (-not ($c -and $c -match 'laoer' -and $c -match 'paper-lab')) { continue }
            & (Join-Path $root 'paper-lab.ps1') restart $n *> $null
            Start-Sleep -Seconds 5
            $nid = [int](Get-Content $f -Raw).Trim()
            $nc = (Get-CimInstance Win32_Process -Filter "ProcessId=$nid" -ErrorAction SilentlyContinue).CommandLine
            if ($nc -and $nc -match 'paper-lab') { Write-Log "모의 $n 재시작 완료" } else { Write-Log "모의 $n 재시작 확인 실패 (실전과 무관)" }
        }
    } catch { Write-Log "모의 재시작 오류 (실전과 무관): $_" }
}

# 결과: '' = 성공, 'tecl' = TECL 봇이 안 켜짐, 그 밖 = TECL 은 켜졌는데 안 켜진 단타 (켜져 있어야 하는 것만):
# 'daytrade'(미장) / 'krtrade'(국장) / 'daytrade krtrade'. 시장마다 따로 확인하고 따로 다시 켠다.
function Restart-Bots($short) {
    $up = $false
    for ($try = 1; $try -le 2; $try++) {
        cmd /c "start.cmd quiet <nul" *> $null
        Start-Sleep -Seconds 15
        if (Test-BotAlive) { $up = $true; break }
        Write-Log "재시작 확인 실패 ($short, $try 번째)"
    }
    if (-not $up) { Restart-Paper; return 'tecl' }
    $down = @()
    foreach ($name in 'daytrade', 'krtrade') {
        & py -3 -m laoer $name --enabled-check *> $null
        if ($LASTEXITCODE -ne 0) { continue }   # 그 시장 단타는 꺼짐
        for ($try = 1; $try -le 2; $try++) {   # 그 단타만 다시 켠다 (TECL·다른 시장은 다시 재시작하지 않음)
            if (Test-ProcAlive $name) { break }
            Write-Log "$name 재시작 확인 실패 ($short, $try 번째)"
            cmd /c "start-$name.cmd <nul" *> $null
            Start-Sleep -Seconds 15
        }
        if (-not (Test-ProcAlive $name)) { $down += $name }
    }
    Restart-Paper
    return ($down -join ' ')
}
function Get-DownNote($fail) {
    $what = ($fail -split ' ' | ForEach-Object { @{ daytrade = '미장 단타(start-daytrade.cmd, state\daytrade.log)'; krtrade = '국장 단타(start-krtrade.cmd, state\krtrade.log)' }[$_] }) -join ', '
    return "[배포] TECL 봇은 켜졌는데 안 켜짐: $what — 배포 미완료. 로그 확인 후 그 cmd 를 직접 실행해 주세요"
}


$lock = Join-Path $state 'deploy.lock'
if ((Test-Path $lock) -and (Get-Item $lock).LastWriteTime -gt (Get-Date).AddMinutes(-30)) { exit 0 }
Set-Content -Path $lock -Value $PID
try {
    if (Test-BusyTime (Get-Date)) { exit 0 }

    $eng = Join-Path $state 'daytrade_engine.json'
    if (Test-Path $eng) {
        try {
            $doc = Get-Content $eng -Raw -Encoding UTF8 | ConvertFrom-Json
            foreach ($k in 'paper', 'live') {
                $s = $doc.$k
                if ($s -and ($s.position -or @($s.positions).Count -gt 0 -or $s.pending_entry -or $s.entry_watch)) { exit 0 }  # 단타 포지션 중: 끝난 뒤에
            }
        } catch { Write-Log "단타 상태를 못 읽어 미룸: $_"; Set-Stuck '단타 상태 파일을 못 읽음'; exit 0 }
    }
    $kr = Join-Path $state 'krtrade\engine.json'
    & py -3 -m laoer krtrade --enabled-check *> $null
    if ($LASTEXITCODE -eq 0 -and (Test-Path $kr)) {   # 꺼 둔 국장 단타의 남은 모의 포지션은 배포를 막지 않는다
        try {
            if (Test-KrBusy (Get-Content $kr -Raw -Encoding UTF8 | ConvertFrom-Json)) { exit 0 }  # 국장 단타 포지션·매수 확인 중: 끝난 뒤에
        } catch { Write-Log "국장 단타 상태를 못 읽어 미룸: $_"; Set-Stuck '국장 단타 상태 파일을 못 읽음'; exit 0 }
    }

    $head = (git rev-parse HEAD).Trim()
    if ((Read-Text $pending) -eq $head) {   # 지난번 가져온 뒤 재시작을 못 끝냄
        $short = $head.Substring(0, 7)
        $fail = Restart-Bots $short
        if (-not $fail) {
            Remove-Item $pending
            Write-Log "밀린 재시작 완료 ($short)"
            Send-Note "[배포] 밀린 재시작 완료 ($short)" 'success'
        } elseif ($fail -ne 'tecl') {   # TECL 은 새 코드로 켜짐: 다시 재시작하지 않게 pending 은 지운다
            Remove-Item $pending
            Write-Log "밀린 재시작: $fail 안 켜짐 ($short)"
            Send-Note "$(Get-DownNote $fail) ($short)" 'error'
        } elseif ((Read-Text (Join-Path $state 'deploy-restartfail.txt')) -ne $head) {   # 알림은 커밋마다 한 번
            Set-Content -Path (Join-Path $state 'deploy-restartfail.txt') -Value $head
            Send-Note "[배포] 봇 재시작 실패 ($short) — 봇이 꺼져 있을 수 있어요. start.cmd 를 직접 실행해 주세요" 'error'
        }
        exit 0
    }

    git fetch -q origin main 2>$null
    if ($LASTEXITCODE -ne 0) { Write-Log 'git fetch 실패'; Set-Stuck 'GitHub 에서 가져오기 실패'; exit 0 }
    $old = $head
    $new = (git rev-parse origin/main).Trim()
    if ($old -eq $new) { Clear-Stuck; exit 0 }
    if ((Read-Text $rolled) -eq $new) { Set-Stuck '점검에 실패해 되돌린 커밋이 그대로'; exit 0 }

    if (git status --porcelain --untracked-files=no) { Write-Log "로컬 수정이 있어 건너뜀 ($new)"; Set-Stuck '서버 폴더에 커밋 안 한 수정이 있음'; exit 0 }
    git merge-base --is-ancestor HEAD origin/main
    if ($LASTEXITCODE -ne 0) { Write-Log "main 이 fast-forward 가 아님, 건너뜀 ($new)"; Set-Stuck '서버에만 있는 커밋 때문에 GitHub 와 갈라짐'; exit 0 }

    $repo = ((git config --get remote.origin.url) -replace '^.*github\.com[:/]', '' -replace '\.git$', '').Trim()
    try {
        $runs = Invoke-RestMethod -Uri "https://api.github.com/repos/$repo/commits/$new/check-runs" -TimeoutSec 20 `
            -Headers @{ 'User-Agent' = 'auto-deploy'; 'Accept' = 'application/vnd.github+json' }
    } catch { Write-Log "GitHub 검사 조회 실패: $($_.Exception.Message)"; Set-Stuck 'GitHub 검사 결과를 못 읽음'; exit 0 }
    $t = @($runs.check_runs | Where-Object { $_.name -eq 'tests' }) | Select-Object -First 1
    if (-not $t -or $t.status -ne 'completed') { Set-Stuck 'GitHub 검사가 안 끝남'; exit 0 }
    if ($t.conclusion -ne 'success') {
        $seen = Join-Path $state 'deploy-failed.txt'
        if ((Read-Text $seen) -ne $new) {
            Set-Content -Path $seen -Value $new
            Write-Log "테스트 실패라 배포 안 함 ($new, $($t.conclusion))"
            Send-Note "[배포] 테스트 실패라 서버에 안 가져옴 ($($new.Substring(0,7)))`n$($t.html_url)" 'warn'
        }
        Set-Stuck 'GitHub 테스트 실패'
        exit 0
    }

    $files = @(git diff --name-only $old $new)
    $code = @($files | Where-Object { $_ -notmatch '^(index\.html|docs/|\.github/)' -and $_ -notmatch '\.md$' })
    $short = "$($old.Substring(0,7))..$($new.Substring(0,7))"
    if ($code.Count -gt 0) { Set-Content -Path $pending -Value $new }   # 가져온 뒤 재시작 전에 멈춰도 다음 번에 재시작
    git merge -q --ff-only origin/main
    if ($LASTEXITCODE -ne 0) { Remove-Item $pending -ErrorAction SilentlyContinue; Write-Log "가져오기 실패 ($new)"; Set-Stuck '가져오기(merge) 실패'; exit 0 }
    Clear-Stuck
    if ($code.Count -eq 0) {
        Write-Log "화면·문서만 바뀜, 봇은 그대로 ($short)"
        Send-Note "[배포] 화면·문서만 반영, 봇은 그대로 ($short)" 'info'
        exit 0
    }

    # 점검: 새 코드가 가져와지고 설정을 읽는지 (토스 등 네트워크 없이 — 토스 장애로 되돌리지 않게)
    & py -3 -c "import laoer.__main__, laoer.bot, laoer.dashboard, laoer.daytrade.engine, laoer.krtrade.engine; from laoer.config import load_config; load_config('config.toml')" *> $null
    if ($LASTEXITCODE -ne 0) {
        git reset -q --hard $old
        Remove-Item $pending -ErrorAction SilentlyContinue
        Set-Content -Path $rolled -Value $new
        Write-Log "새 코드 점검 실패, $old 로 되돌림 ($short)"
        Send-Note "[배포] 새 코드 점검 실패로 되돌림 ($short) — 봇은 이전 코드로 계속" 'error'
        exit 0
    }
    $fail = Restart-Bots $short
    if ($fail -and $fail -ne 'tecl') {
        Remove-Item $pending
        Write-Log "배포 미완료: $fail 안 켜짐 ($short): $($code -join ', ')"
        Send-Note "$(Get-DownNote $fail) ($short)" 'error'
    } elseif (-not $fail) {
        Remove-Item $pending
        Write-Log "배포 완료, 봇 재시작 ($short): $($code -join ', ')"
        Send-Note "[배포] 새 코드로 봇 재시작 ($short)`n$((git log --format='%s' -1 $new) -replace '\s+\(#\d+\)$', '')" 'success'
    } else {
        Write-Log "배포 후 봇 재시작 실패 ($short)"
        Send-Note "[배포] 새 코드는 받았는데 봇 재시작 실패 ($short) — 봇이 꺼져 있을 수 있어요. start.cmd 를 직접 실행해 주세요" 'error'
    }
} finally {
    Remove-Item $lock -ErrorAction SilentlyContinue
}
