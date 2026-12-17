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
    for href in ('href="/form-import/"', 'href="/import/"', 'href="/settings/"', 'action="/logout"'):
        assert href in more
    # ปุ่มที่ซ่อนบนมือถือ (อยู่ใน "อื่น ๆ" แทน)
    assert n.count('class="extra') == 3 and 'class="logout extra"' in n
    # ปุ่มหลักบนมือถือ 4 ปุ่ม + อื่น ๆ = 5 ช่อง
    main_items = re.findall(r'<span class="txt-s" aria-hidden="true">([^<]+)</span>', n[:n.index('class="extra')])
    assert main_items == ["ค้นหา", "ขัดแย้ง", "รายงาน", "เงื่อนไข"]


def test_more_marked_active_on_settings(client):
    login(client, "admin1")
    n = nav(client.get("/settings/").get_data(as_text=True))
    assert re.search(r'<summary class="active"', n)


def test_staff_menu_more_has_form_import_only(client):
    login(client, "staff1")
    n = nav(client.get("/").get_data(as_text=True))
    assert '<details class="more">' in n and "/import/" not in n and "/settings/" not in n
    more = n[n.index('<details class="more">'):]
    assert 'href="/form-import/"' in more and 'action="/logout"' in more
    main_items = re.findall(r'<span class="txt-s" aria-hidden="true">([^<]+)</span>', n[:n.index('class="extra')])
    assert main_items == ["ค้นหา", "ขัดแย้ง", "รายงาน", "เงื่อนไข"]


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


def test_font_size_buttons(client):
    # ปุ่ม ก- ก ก+ อยู่ในเมนูซ้าย (เดสก์ท็อป) และหัวหน้า (แท็บเล็ต/มือถือ) สคริปต์โหลดใน <head> จากเครื่องนี้
    login(client, "staff1")
    html = client.get("/").get_data(as_text=True)
    assert html.index("fontsize.js") < html.index("</head>")
    assert html.count('data-fs-step="1"') == 2 and html.count('data-fs-step="-1"') == 2
    assert 'class="fontsize fs-nav"' in nav(html) and 'class="fontsize fs-top"' in html
    js = (STATIC / "fontsize.js").read_text(encoding="utf-8")
    assert "localStorage" in js and "fetch" not in js and "MAX = 2" in js
    css = (STATIC / "style.css").read_text(encoding="utf-8")
    assert 'html[data-fs="2"] { font-size: 125%; }' in css and "font: 1rem/1.6" in css
    # หน้าพิมพ์มีตัวเลือกขนาดของตัวเอง ไม่ใช้ปุ่มนี้
    assert "fontsize.js" not in client.get("/reports/print").get_data(as_text=True)
