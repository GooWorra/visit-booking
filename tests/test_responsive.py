"""เมนู responsive และค่าการพิมพ์ A4 (ตรวจ markup/CSS; ตรวจการแสดงผลจริงด้วยเบราว์เซอร์ในเฟส 5)"""
import re
from pathlib import Path

from conftest import login

STATIC = Path(__file__).resolve().parent.parent / "app" / "static"


def nav(html: str) -> str:
    return re.search(r'<nav class="sidenav".*?</nav>', html, re.S).group(0)


def test_admin_mobile_menu_has_more(client):
    login(client, "admin1")
    n = nav(client.get("/").get_data(as_text=True))
    assert '<details class="more">' in n
    more = n[n.index('<details class="more">'):]
    for href in ('href="/import/"', 'href="/settings/"', 'action="/logout"'):
        assert href in more
    # ปุ่มที่ซ่อนบนมือถือ (อยู่ใน "อื่น ๆ" แทน)
    assert n.count('class="extra') == 2 and 'class="logout extra"' in n
    # ปุ่มหลักบนมือถือ 4 ปุ่ม + อื่น ๆ = 5 ช่อง
    main_items = re.findall(r'<span class="txt-s" aria-hidden="true">([^<]+)</span>', n[:n.index('class="extra')])
    assert main_items == ["ค้นหา", "ขัดแย้ง", "รายงาน", "เงื่อนไข"]


def test_more_marked_active_on_settings(client):
    login(client, "admin1")
    n = nav(client.get("/settings/").get_data(as_text=True))
    assert re.search(r'<summary class="active"', n)


def test_staff_menu_five_items_no_more(client):
    login(client, "staff1")
    n = nav(client.get("/").get_data(as_text=True))
    assert "details" not in n and "/import/" not in n
    assert re.findall(r'class="txt-s" aria-hidden="true">([^<]+)<', n) == ["ค้นหา", "ขัดแย้ง", "รายงาน", "เงื่อนไข", "ออก"]


def test_links_have_accessible_name_when_collapsed(client):
    login(client, "admin1")
    n = nav(client.get("/").get_data(as_text=True))
    for a in re.findall(r"<a [^>]+>", n):
        assert 'title="' in a
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    # แท็บเล็ตซ่อนชื่อเมนูแบบที่โปรแกรมอ่านหน้าจอยังอ่านได้ ไม่ใช้ display:none
    assert ".sidenav .txt { display: none; }" not in css


def test_breakpoints():
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    assert "@media (max-width: 1199px)" in css  # แท็บเล็ต (รวม 1024 แนวนอน) เมนูย่อ
    assert "@media (max-width: 767px)" in css   # มือถือ เมนูล่าง ตารางการ์ด
    assert "table.cards thead { display: none; }" in css


def test_print_css_a4_page_numbers_and_round_breaks(client):
    css = (STATIC / "report_print.css").read_text(encoding="utf-8")
    assert 'counter(page) " / " counter(pages)' in css
    assert ".sheet + .sheet { break-before: page; }" in css
    assert ".roster tbody { break-inside: avoid; }" in css
    assert "display: table-header-group" in css
    assert ".roster th.pagehead { padding-top: 8px; }" in css  # กันวรรณยุกต์หัวกระดาษพิมพ์ติดท้ายหน้าก่อน
    login(client, "staff1")
    html = client.get("/reports/print?orient=landscape").get_data(as_text=True)
    assert "@page { size: A4 landscape; }" in html
