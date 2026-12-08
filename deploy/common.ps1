# ฟังก์ชันที่ install.ps1 / uninstall.ps1 ใช้ร่วมกัน (ไม่แก้ระบบเอง)

function Get-ProjectRoot { (Resolve-Path (Join-Path $PSScriptRoot "..")).Path }

function Test-IsAdmin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    (New-Object Security.Principal.WindowsPrincipal $id).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

# ทุกขั้นที่แก้ระบบต้องผ่านฟังก์ชันนี้ เพื่อให้ -DryRun แสดงขั้นตอนโดยไม่ทำจริง
function Invoke-Step([string]$Description, [scriptblock]$Action) {
    if ($script:DryRun) { Write-Host "[ทดลอง] $Description"; return }
    Write-Host "-> $Description"
    & $Action
}

function Assert-ExitCode([string]$What) {
    if ($LASTEXITCODE -ne 0) { throw "$What ไม่สำเร็จ (รหัส $LASTEXITCODE)" }
}

# หา nssm.exe: ค่าที่ระบุ > deploy\nssm.exe > deploy\nssm\win64\nssm.exe > PATH (ไม่ดาวน์โหลดเอง)
function Resolve-Nssm([string]$Given, [string]$Root) {
    $candidates = @()
    if ($Given) { $candidates += $Given }
    $candidates += (Join-Path $Root "deploy\nssm.exe"), (Join-Path $Root "deploy\nssm\win64\nssm.exe")
    foreach ($c in $candidates) { if (Test-Path $c -PathType Leaf) { return (Resolve-Path $c).Path } }
    $cmd = Get-Command nssm.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    if ($script:DryRun) { return "<ไม่พบ nssm.exe — ต้องวางไว้ที่ deploy\nssm.exe ก่อนติดตั้งจริง>" }
    throw "ไม่พบ nssm.exe ให้ดาวน์โหลดจาก https://nssm.cc/download (ฟรี) แล้ววาง win64\nssm.exe ไว้ที่ deploy\nssm.exe หรือระบุ -NssmPath"
}

# ที่อยู่ต้นทางที่อนุญาต: ยอมเฉพาะคำสำคัญเครือข่ายภายในหรือช่วง IP ส่วนตัว (RFC 1918) ไม่ยอม Any/Internet
function Get-RemoteAddressList([string]$Value) {
    $items = @($Value -split '\s*,\s*' | Where-Object { $_ })
    if ($items.Count -eq 0) { throw "ต้องระบุ -RemoteAddress" }
    foreach ($a in $items) {
        if ($a -in @("LocalSubnet", "LocalSubnet4")) { continue }
        if ($a -match '^(10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3})(/(\d|[12]\d|3[0-2]))?$') {
            $prefix = if ($a -match '/(\d+)$') { [int]$Matches[1] } else { 32 }
            $min = if ($a.StartsWith("10.")) { 8 } elseif ($a.StartsWith("172.")) { 12 } else { 16 }
            if ($prefix -lt $min) { throw "ช่วง $a กว้างเกินเครือข่ายส่วนตัว" }
            continue
        }
        throw "ไม่อนุญาต '$a': ใช้ได้เฉพาะ LocalSubnet หรือ IP/ช่วง IP ภายใน (10.x, 172.16-31.x, 192.168.x)"
    }
    return , $items
}

function Get-LanAddresses {
    Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" } |
        Select-Object -ExpandProperty IPAddress
}
