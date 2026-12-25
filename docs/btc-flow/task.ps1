# 비트코인 수급 모의봇 예약 등록: 로그인 때 + 1분마다 한 번 돌고 끝남, 창 없음. 주문 기능 없음. 실행 폴더 C:\mode\btc-flow 에서 실행
# 끄기: py -3 flow.py stop   (예약까지 지우기: Unregister-ScheduledTask btc-flow)
$py = (Get-Command pyw).Source
Register-ScheduledTask -Force -TaskName 'btc-flow' `
  -Trigger (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME), (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 1)) `
  -Action (New-ScheduledTaskAction -Execute $py -Argument '-3 -B flow.py' -WorkingDirectory 'C:\mode\btc-flow') `
  -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 3))
Start-ScheduledTask btc-flow
