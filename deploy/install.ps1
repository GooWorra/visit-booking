<#
.SYNOPSIS
  ติดตั้งระบบจองเยี่ยมญาติใกล้ชิดเป็นบริการ Windows (NSSM) + firewall เฉพาะเครือข่ายภายใน + สำรองรายวัน (Task Scheduler)

.DESCRIPTION
  ต้องรันใน PowerShell แบบ "Run as administrator" (ยกเว้น -DryRun)
  ไม่ดาวน์โหลดอะไรเอง: ต้องวาง nssm.exe ไว้ที่ deploy\nssm.exe หรือระบุ -NssmPath
  ไม่ลบข้อมูลเดิม (instance\visit.db และไฟล์สำรอง)
  ดูคู่มือ docs\install.md

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File deploy\install.ps1 -DryRun
  powershell -ExecutionPolicy Bypass -File deploy\install.ps1
  powershell -ExecutionPolicy Bypass -File deploy\install.ps1 -Port 8080 -BackupTime 02:00 -RemoteAddress LocalSubnet
#>
[CmdletBinding()]
param(
    [string]$NssmPath = "",
    [int]$Port = 8080,
    [string]$ServiceName = "VisitBooking",
    # เครื่องที่เข้าได้: LocalSubnet = วงเครือข่ายเดียวกับเครื่องนี้ หรือระบุช่วง เช่น "192.168.1.0/24,10.10.0.0/16"
    [string]$RemoteAddress = "LocalSubnet",
    [string]$BackupTime = "02:00",
    [string]$PythonLauncher = "py -3.12",
    [switch]$SkipFirewall,
    [switch]$SkipBackupTask,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")

$Root = Get-ProjectRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$LogDir = Join-Path $Root "instance\logs"
$TaskName = "$ServiceName-DailyBackup"
$RuleName = "$ServiceName (เครือข่ายภายใน TCP $Port)"

Write-Host "== ติดตั้งระบบจองเยี่ยมญาติใกล้ชิด ==" -ForegroundColor Cyan
Write-Host "โฟลเดอร์โปรแกรม: $Root"
if ($DryRun) { Write-Host "โหมดทดลอง: แสดงขั้นตอนเท่านั้น ไม่แก้ไขระบบ" -ForegroundColor Yellow }
elseif (-not (Test-IsAdmin)) { throw "ต้องเปิด PowerShell แบบ Run as administrator" }

# 1) ตรวจค่าที่ส่งมา
if ($Port -lt 1 -or $Port -gt 65535) { throw "พอร์ตไม่ถูกต้อง: $Port" }
if ($BackupTime -notmatch '^([01]\d|2[0-3]):[0-5]\d$') { throw "เวลาสำรองต้องเป็น HH:mm เช่น 02:00" }
$RemoteList = Get-RemoteAddressList $RemoteAddress
$Nssm = Resolve-Nssm $NssmPath $Root
Write-Host "NSSM: $Nssm"

# 2) Python + แพ็กเกจ
if (-not (Test-Path $Python)) {
    Invoke-Step "สร้าง .venv ด้วย $PythonLauncher และติดตั้งแพ็กเกจจาก requirements.txt" {
        $exe, $rest = $PythonLauncher -split ' '
        & $exe @rest -m venv (Join-Path $Root ".venv"); Assert-ExitCode "สร้าง .venv"
        & $Python -m pip install -r (Join-Path $Root "requirements.txt"); Assert-ExitCode "pip install"
    }
} else { Write-Host "พบ .venv แล้ว" }

# 3) ตรวจไฟล์ตั้งค่าและอัปเกรดฐานข้อมูล (migration) ก่อนเริ่มบริการ
Invoke-Step "ตรวจ config\settings.toml และอัปเกรดฐานข้อมูล" {
    Push-Location $Root
    try { & $Python -c "from app import create_app; create_app(); print('ตั้งค่าและฐานข้อมูลพร้อม')"; Assert-ExitCode "ตรวจตั้งค่า" }
    finally { Pop-Location }
}

# 4) บริการ Windows ด้วย NSSM (เริ่มเองเมื่อเปิดเครื่อง, รีสตาร์ตเองเมื่อโปรแกรมหยุด)
$existing = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
if ($existing) {
    Invoke-Step "หยุดบริการ $ServiceName เดิมเพื่อปรับค่า" { Stop-Service $ServiceName -Force -ErrorAction SilentlyContinue }
} else {
    Invoke-Step "nssm install $ServiceName" { & $Nssm install $ServiceName $Python; Assert-ExitCode "nssm install" }
}
$nssmSettings = [ordered]@{
    Application         = $Python
    AppParameters       = "run.py --host 0.0.0.0 --port $Port"
    AppDirectory        = $Root
    DisplayName         = "ระบบจองเยี่ยมญาติใกล้ชิด ($ServiceName)"
    Description         = "เว็บภายในสำหรับเจ้าหน้าที่ http://<เครื่องนี้>:$Port"
    Start               = "SERVICE_DELAYED_AUTO_START"
    AppStdout           = (Join-Path $LogDir "service.log")
    AppStderr           = (Join-Path $LogDir "service.log")
    AppRotateFiles      = "1"
    AppRotateOnline     = "1"
    AppRotateBytes      = "1048576"
    AppExit             = "Default Restart"
    AppRestartDelay     = "5000"
    AppStopMethodSkip   = "0"
    AppEnvironmentExtra = "PYTHONIOENCODING=utf-8"
}
Invoke-Step "สร้างโฟลเดอร์ log $LogDir" { New-Item -ItemType Directory -Force $LogDir | Out-Null }
foreach ($k in $nssmSettings.Keys) {
    $v = $nssmSettings[$k]
    Invoke-Step "nssm set $ServiceName $k $v" {
        if ($k -eq "AppExit") { & $Nssm set $ServiceName AppExit Default Restart }
        else { & $Nssm set $ServiceName $k $v }
        Assert-ExitCode "nssm set $k"
    }
}

# 5) Firewall: เปิดพอร์ตขาเข้าเฉพาะเครือข่ายภายใน (โปรไฟล์ Domain/Private และที่อยู่ต้นทางที่กำหนด)
if (-not $SkipFirewall) {
    Invoke-Step "ลบกฎ firewall เดิมชื่อ '$RuleName' (ถ้ามี)" {
        Get-NetFirewallRule -DisplayName $RuleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    }
    Invoke-Step "สร้างกฎ firewall ขาเข้า TCP $Port โปรไฟล์ Domain,Private จาก $($RemoteList -join ', ')" {
        New-NetFirewallRule -DisplayName $RuleName -Group $ServiceName -Direction Inbound -Action Allow `
            -Protocol TCP -LocalPort $Port -Profile Domain, Private -RemoteAddress $RemoteList | Out-Null
    }
    $public = @(Get-NetConnectionProfile -ErrorAction SilentlyContinue | Where-Object NetworkCategory -eq "Public")
    if ($public.Count -gt 0) {
        Write-Warning ("เครือข่าย '" + ($public.Name -join "', '") + "' เป็นแบบ Public กฎนี้จะไม่เปิดให้ " +
            "ให้เปลี่ยนเป็น Private ตามคู่มือ docs\install.md หัวข้อ firewall")
    }
}

# 6) สำรองรายวันด้วย Task Scheduler (บัญชี SYSTEM, เก็บไฟล์ตลอด ไม่ลบ)
if (-not $SkipBackupTask) {
    Invoke-Step "สร้าง/แทนที่งาน Task Scheduler '$TaskName' ทุกวันเวลา $BackupTime" {
        $action = New-ScheduledTaskAction -Execute $Python -Argument "scripts\daily_backup.py" -WorkingDirectory $Root
        $trigger = New-ScheduledTaskTrigger -Daily -At $BackupTime
        $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
        $set = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1) `
            -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 10) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
        Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal `
            -Settings $set -Description "สำรองฐานข้อมูลระบบจองเยี่ยมญาติใกล้ชิดวันละครั้ง (เก็บตลอด ไม่ลบ)" -Force | Out-Null
    }
    Invoke-Step "สำรองครั้งแรกทันที (ตรวจว่างานทำงานได้)" {
        Start-ScheduledTask -TaskName $TaskName
        Start-Sleep -Seconds 15
        $info = Get-ScheduledTaskInfo -TaskName $TaskName
        Write-Host "ผลการสำรองครั้งแรก: LastTaskResult = $($info.LastTaskResult) (0 = สำเร็จ, 2 = ดิสก์ใกล้เต็ม)"
    }
}

# 7) เริ่มบริการและตรวจว่าเปิดหน้าเว็บได้
Invoke-Step "เริ่มบริการ $ServiceName และตรวจ http://127.0.0.1:$Port/login" {
    Start-Service $ServiceName
    $ok = $false
    foreach ($i in 1..20) {
        Start-Sleep -Seconds 2
        try {
            $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 "http://127.0.0.1:$Port/login"
            if ($r.StatusCode -eq 200) { $ok = $true; break }
        } catch { }
    }
    if (-not $ok) { throw "บริการไม่ตอบสนอง ดู $LogDir\service.log" }
    Write-Host "บริการทำงานแล้ว" -ForegroundColor Green
}

$ips = @(Get-LanAddresses)
Write-Host ""
if ($DryRun) { Write-Host "จบการทดลอง (ยังไม่ได้ติดตั้งจริง) เมื่อติดตั้งจริง เครื่องอื่นจะเปิดได้ที่:" -ForegroundColor Yellow }
else { Write-Host "เสร็จแล้ว เครื่องอื่นในเครือข่ายภายในเปิดได้ที่:" -ForegroundColor Green }
foreach ($ip in $ips) { Write-Host "  http://$($ip):$Port" }
Write-Host "สร้างบัญชีผู้ใช้จริง: .venv\Scripts\python scripts\create_user.py <ชื่อบัญชี> <ชื่อ> <admin|staff>"
