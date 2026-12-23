# 'MAX 구독료 벌기' 카드 올리기 예약 등록: 1시간마다, 창 없음. 주문 기능 없음 (maxfee.py). 서버 폴더에서 실행
# 끄기: Unregister-ScheduledTask maxfee-card
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
Register-ScheduledTask -Force -TaskName 'maxfee-card' -Trigger (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Hours 1)) `
  -Action (New-ScheduledTaskAction -Execute (Get-Command pyw).Source -Argument '-3 -B docs\dashboard\maxfee.py' -WorkingDirectory $root) `
  -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 5))
