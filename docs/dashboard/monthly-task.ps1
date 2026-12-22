# 월말 결산 예약 등록: 매달 1일 08:20, PC 가 꺼져 있었으면 켜진 뒤 한 번. 창 없음. 주문 기능 없음 (monthly.py)
# 끄기: Unregister-ScheduledTask month-report
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$months = -join ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December' | ForEach-Object { "<$_ />" })
$start = (Get-Date -Day 1).AddMonths(1).ToString('yyyy-MM-dd')   # 다음 달 1일부터 (등록하자마자 밀린 것으로 돌지 않게)
Register-ScheduledTask -Force -TaskName 'month-report' -Xml @"
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers><CalendarTrigger><StartBoundary>${start}T08:20:00</StartBoundary><ScheduleByMonth><DaysOfMonth><Day>1</Day></DaysOfMonth><Months>$months</Months></ScheduleByMonth></CalendarTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>$([Security.Principal.WindowsIdentity]::GetCurrent().User.Value)</UserId><LogonType>InteractiveToken</LogonType></Principal></Principals>
  <Settings><StartWhenAvailable>true</StartWhenAvailable><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries><ExecutionTimeLimit>PT4H</ExecutionTimeLimit></Settings>
  <Actions Context="Author"><Exec><Command>$((Get-Command pyw).Source)</Command><Arguments>-3 -B docs\dashboard\monthly.py</Arguments><WorkingDirectory>$root</WorkingDirectory></Exec></Actions>
</Task>
"@
