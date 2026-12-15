# 서버 PC 자동 배포: GitHub main 에 새 커밋이 있고 그 커밋의 "tests" 검사가 성공했으면 가져와서 봇을 다시 켠다.
# 작업 스케줄러가 5분마다 부른다 (auto-deploy-on.cmd 로 등록, auto-deploy-off.cmd 로 해제). 기록: state\deploy.log
#
# 가져오지 않거나 미루는 경우:
#   - 로컬에 커밋 안 된 수정이 있거나 main 이 앞으로만 가는(fast-forward) 변경이 아님
#   - 22:40~22:46 (TECL 주문 시간 근처)
#   - 단타가 포지션·진입 주문을 들고 있음 (끝난 뒤 다음 확인 때)
#   - GitHub 테스트가 아직 안 끝났거나 실패 (실패는 커밋마다 한 번 알림)
# 화면(index.html)·문서·.github 만 바뀌면 가져오기만 하고 봇은 그대로 둔다.
# 가져온 뒤 `laoer status` 가 실패하면 이전 커밋으로 되돌리고 알린다.

$ErrorActionPreference = 'Continue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8   # git·python 출력(한글)을 UTF-8 로 읽기
$root = $PSScriptRoot
Set-Location $root
$state = Join-Path $root 'state'
if (-not (Test-Path $state)) { New-Item -ItemType Directory $state | Out-Null }
$log = Join-Path $state 'deploy.log'
function Write-Log($m) { Add-Content -Path $log -Value ("{0} {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $m) -Encoding UTF8 }
function Send-Note($m, $level = 'info') { & py -3 -m laoer notify $m --level $level *> $null }

$lock = Join-Path $state 'deploy.lock'
if ((Test-Path $lock) -and (Get-Item $lock).LastWriteTime -gt (Get-Date).AddMinutes(-30)) { exit 0 }
Set-Content -Path $lock -Value $PID
try {
    git fetch -q origin main 2>$null
    if ($LASTEXITCODE -ne 0) { Write-Log 'git fetch 실패'; exit 0 }
    $old = (git rev-parse HEAD).Trim()
    $new = (git rev-parse origin/main).Trim()
    if ($old -eq $new) { exit 0 }

    if (git status --porcelain --untracked-files=no) { Write-Log "로컬 수정이 있어 건너뜀 ($new)"; exit 0 }
    git merge-base --is-ancestor HEAD origin/main
    if ($LASTEXITCODE -ne 0) { Write-Log "main 이 fast-forward 가 아님, 건너뜀 ($new)"; exit 0 }

    $now = Get-Date
    $m = $now.Hour * 60 + $now.Minute
    if ($m -ge (22 * 60 + 40) -and $m -le (22 * 60 + 46)) { exit 0 }

    $eng = Join-Path $state 'daytrade_engine.json'
    if (Test-Path $eng) {
        try {
            $doc = Get-Content $eng -Raw -Encoding UTF8 | ConvertFrom-Json
            foreach ($k in 'paper', 'live') {
                $s = $doc.$k
                if ($s -and ($s.position -or $s.pending_entry -or $s.entry_watch)) { Write-Log "단타 포지션 중이라 미룸 ($new)"; exit 0 }
            }
        } catch { Write-Log "단타 상태를 못 읽어 미룸: $_"; exit 0 }
    }

    $repo = ((git config --get remote.origin.url) -replace '^.*github\.com[:/]', '' -replace '\.git$', '').Trim()
    try {
        $runs = Invoke-RestMethod -Uri "https://api.github.com/repos/$repo/commits/$new/check-runs" -TimeoutSec 20 `
            -Headers @{ 'User-Agent' = 'auto-deploy'; 'Accept' = 'application/vnd.github+json' }
    } catch { Write-Log "GitHub 검사 조회 실패: $($_.Exception.Message)"; exit 0 }
    $t = @($runs.check_runs | Where-Object { $_.name -eq 'tests' }) | Select-Object -First 1
    if (-not $t -or $t.status -ne 'completed') { exit 0 }
    if ($t.conclusion -ne 'success') {
        $seen = Join-Path $state 'deploy-failed.txt'
        if (-not ((Test-Path $seen) -and ((Get-Content $seen -Raw).Trim() -eq $new))) {
            Set-Content -Path $seen -Value $new
            Write-Log "테스트 실패라 배포 안 함 ($new, $($t.conclusion))"
            Send-Note "[배포] 테스트 실패라 서버에 안 가져옴 ($($new.Substring(0,7)))`n$($t.html_url)" 'warn'
        }
        exit 0
    }

    $files = @(git diff --name-only $old $new)
    $code = @($files | Where-Object { $_ -notmatch '^(index\.html|docs/|\.github/)' -and $_ -notmatch '\.md$' })
    git merge -q --ff-only origin/main
    if ($LASTEXITCODE -ne 0) { Write-Log "가져오기 실패 ($new)"; exit 0 }
    $short = "$($old.Substring(0,7))..$($new.Substring(0,7))"
    if ($code.Count -eq 0) { Write-Log "화면·문서만 바뀜, 봇은 그대로 ($short)"; exit 0 }

    & py -3 -m laoer status *> $null
    if ($LASTEXITCODE -ne 0) {
        git reset -q --hard $old
        Write-Log "새 코드 점검(status) 실패, $old 로 되돌림 ($short)"
        Send-Note "[배포] 새 코드 점검 실패로 되돌림 ($short) — 봇은 이전 코드로 계속" 'error'
        exit 0
    }
    cmd /c "start.cmd quiet <nul" *> $null
    Write-Log "배포 완료, 봇 재시작 ($short): $($code -join ', ')"
    Send-Note "[배포] 새 코드로 봇 재시작 ($short)`n$((git log --format='%s' -1 $new) -replace '\s+\(#\d+\)$', '')" 'success'
} finally {
    Remove-Item $lock -ErrorAction SilentlyContinue
}
