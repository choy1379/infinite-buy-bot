# 비트코인 초단타 '학습 모의' 예약 등록: 10분마다 한 번 돌고 끝남, 창 없음. 주문 기능 없음. 실행 폴더 C:\mode\btc-learn (learn.py 를 복사해 둔 곳)
# 끄기: Unregister-ScheduledTask btc-learn
$py = (Get-Command pyw).Source
Register-ScheduledTask -Force -TaskName 'btc-learn' `
  -Trigger (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 10)) `
  -Action (New-ScheduledTaskAction -Execute $py -Argument '-3 -B learn.py' -WorkingDirectory 'C:\mode\btc-learn') `
  -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 9))
