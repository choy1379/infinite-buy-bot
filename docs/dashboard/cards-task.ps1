# 대시보드 카드 올리기 예약 등록: 10분마다, 창 없음. 주문 기능 없음 (maxfee.py, krlab.py, holdings.py). 서버 폴더에서 실행
# 끄기: Unregister-ScheduledTask dashboard-cards
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$py = (Get-Command pyw).Source
$run = 'maxfee', 'krlab', 'holdings' | ForEach-Object { New-ScheduledTaskAction -Execute $py -Argument "-3 -B docs\dashboard\$_.py" -WorkingDirectory $root }
Register-ScheduledTask -Force -TaskName 'dashboard-cards' -Trigger (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 10)) -Action $run `
  -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 5))
