"""สคริปต์ติดตั้ง (PowerShell) ทดสอบเฉพาะส่วนที่ไม่แก้ระบบ: ไวยากรณ์ -DryRun และการตรวจค่า"""
import logging
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from app import logsafe

ROOT = Path(__file__).resolve().parent.parent
DEPLOY = ROOT / "deploy"
PS = shutil.which("powershell") if sys.platform == "win32" else None
needs_ps = pytest.mark.skipif(not PS, reason="ต้องใช้ Windows PowerShell")


def ps(command: str) -> subprocess.CompletedProcess:
    return subprocess.run([PS, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                           "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " + command],
                          capture_output=True, text=True, encoding="utf-8", cwd=ROOT, timeout=120)


def test_scripts_exist_with_bom():
    for name in ("install.ps1", "uninstall.ps1", "common.ps1"):
        b = (DEPLOY / name).read_bytes()
        assert b.startswith(b"\xef\xbb\xbf"), f"{name} ต้องเป็น UTF-8 มี BOM (PowerShell 5.1 อ่านภาษาไทย)"


@needs_ps
def test_powershell_syntax():
    files = ", ".join(f"'{p}'" for p in DEPLOY.glob("*.ps1"))
    r = ps(f"$bad = 0; foreach ($f in @({files})) {{ $e = $null; "
           "[void][Management.Automation.Language.Parser]::ParseFile($f, [ref]$null, [ref]$e); "
           "foreach ($x in $e) { Write-Output \"$f $($x.Extent.StartLineNumber): $($x.Message)\"; $bad++ } }; "
           "exit $bad")
    assert r.returncode == 0, r.stdout + r.stderr


@needs_ps
@pytest.mark.parametrize("script", ["install.ps1", "uninstall.ps1"])
def test_dry_run_changes_nothing(script):
    r = ps(f"& '{DEPLOY / script}' -DryRun")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "โหมดทดลอง" in r.stdout
    assert "-> " not in r.stdout  # ไม่มีขั้นใดทำจริง


@needs_ps
def test_install_dry_run_steps():
    out = ps(f"& '{DEPLOY / 'install.ps1'}' -DryRun -Port 8090 -BackupTime 03:30").stdout
    for s in ("SERVICE_DELAYED_AUTO_START", "--port 8090", "Domain,Private", "LocalSubnet", "03:30", "AppExit Default Restart"):
        assert s in out, s


@needs_ps
@pytest.mark.parametrize("value,ok", [
    ("LocalSubnet", True), ("192.168.1.0/24", True), ("10.0.0.0/8,172.16.5.10", True),
    ("Any", False), ("8.8.8.8", False), ("0.0.0.0/0", False), ("192.168.0.0/8", False), ("Internet", False),
])
def test_remote_address_only_private(value, ok):
    r = ps(f". '{DEPLOY / 'common.ps1'}'; Get-RemoteAddressList '{value}' | Out-Null")
    assert (r.returncode == 0) is ok, r.stdout + r.stderr


@needs_ps
def test_bad_backup_time_rejected():
    r = ps(f"& '{DEPLOY / 'install.ps1'}' -DryRun -BackupTime 25:00")
    assert r.returncode != 0


def test_log_redacts_personal_numbers():
    rec = logging.LogRecord("x", logging.ERROR, __file__, 1, "Exception on /prisoners/%s [GET] tel 081-234-5678",
                            ("9900000123",), None)
    try:
        raise KeyError("9900000123")
    except KeyError:
        rec.exc_info = sys.exc_info()
    logsafe.RedactFilter().filter(rec)
    msg = rec.getMessage()
    assert "9900000123" not in msg and "234" not in msg
    assert "KeyError" in msg and rec.exc_info is None
