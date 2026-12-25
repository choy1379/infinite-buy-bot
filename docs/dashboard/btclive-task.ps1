# 비트코인 차트용 작은 서버 예약 등록: 로그인 때 + 5분마다(죽었으면 다시), 창 없음. 주문 기능 없음. 서버 폴더에서 실행
# 끄기: Unregister-ScheduledTask btc-live 뒤 그 pyw 프로세스 종료, tailscale funnel --https=443 --set-path /btc off
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$py = (Get-Command pyw).Source
Register-ScheduledTask -Force -TaskName 'btc-live' `
  -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME), (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5)) `
  -Action (New-ScheduledTaskAction -Execute $py -Argument '-3 -B docs\dashboard\btclive.py' -WorkingDirectory $root) `
  -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero))
Start-ScheduledTask btc-live
