<#
.SYNOPSIS
  ถอนการติดตั้งบริการ กฎ firewall และงานสำรองรายวัน ของระบบจองเยี่ยมญาติใกล้ชิด

.DESCRIPTION
  ไม่ลบข้อมูล: instance\visit.db, ไฟล์สำรอง, ไฟล์ตั้งค่า และโฟลเดอร์โปรแกรมยังอยู่ครบ
  ต้องรันแบบ Run as administrator (ยกเว้น -DryRun)

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File deploy\uninstall.ps1 -DryRun
  powershell -ExecutionPolicy Bypass -File deploy\uninstall.ps1
#>
[CmdletBinding()]
param(
    [string]$NssmPath = "",
    [string]$ServiceName = "VisitBooking",
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")

$Root = Get-ProjectRoot
$TaskName = "$ServiceName-DailyBackup"

Write-Host "== ถอนการติดตั้งระบบจองเยี่ยมญาติใกล้ชิด (ไม่ลบข้อมูล) ==" -ForegroundColor Cyan
if ($DryRun) { Write-Host "โหมดทดลอง: แสดงขั้นตอนเท่านั้น ไม่แก้ไขระบบ" -ForegroundColor Yellow }
elseif (-not (Test-IsAdmin)) { throw "ต้องเปิด PowerShell แบบ Run as administrator" }

if (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue) {
    $Nssm = Resolve-Nssm $NssmPath $Root
    Invoke-Step "หยุดบริการ $ServiceName" { Stop-Service $ServiceName -Force -ErrorAction SilentlyContinue }
    Invoke-Step "nssm remove $ServiceName confirm" { & $Nssm remove $ServiceName confirm; Assert-ExitCode "nssm remove" }
} else { Write-Host "ไม่พบบริการ $ServiceName" }

if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
    Invoke-Step "ลบงาน Task Scheduler '$TaskName' (ไฟล์สำรองเดิมยังอยู่)" {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }
} else { Write-Host "ไม่พบงาน $TaskName" }

$rules = @(Get-NetFirewallRule -Group $ServiceName -ErrorAction SilentlyContinue)
if ($rules.Count -gt 0) {
    Invoke-Step "ลบกฎ firewall กลุ่ม $ServiceName ($($rules.Count) กฎ)" { $rules | Remove-NetFirewallRule }
} else { Write-Host "ไม่พบกฎ firewall กลุ่ม $ServiceName" }

Write-Host "เสร็จแล้ว ข้อมูลยังอยู่ที่ $Root\instance และโฟลเดอร์สำรองตาม config\settings.toml" -ForegroundColor Green
