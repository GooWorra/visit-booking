"""ส่งออกรายชื่อแยกรอบเป็น Excel (openpyxl) — แยกชีตต่อรอบ หรือรวมชีตเดียว"""
from __future__ import annotations

import io
import re

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import thai
from .reports import columns_for, flat_rows

TITLE = "รายชื่อผู้มาเยี่ยมญาติใกล้ชิด"
WIDTHS = {"ลำดับ": 7, "รหัสผู้ต้องขัง": 14, "ชื่อ–นามสกุลผู้ต้องขัง": 28, "แดน": 7, "ชื่อญาติ": 26, "เลขประจำตัวประชาชน": 19,
          "ความสัมพันธ์": 14, "เบอร์โทร": 13, "จังหวัด/อำเภอ": 26, "ผู้ประสานงานหลัก": 12, "ช่องทาง": 12, "จำนวนญาติ": 10, "วันที่ลงจอง": 20,
          "วันที่": 22, "รอบ": 22}
TEXT_COLS = {"รหัสผู้ต้องขัง", "เลขประจำตัวประชาชน", "เบอร์โทร"}
_BAD = re.compile(r"[\[\]:*?/\\]")
_HEAD_FILL = PatternFill("solid", fgColor="E0F2FE")
_THIN = Side(style="thin", color="94A3B8")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _put(ws, row: int, col: int, value):
    c = ws.cell(row=row, column=col, value=value)
    if isinstance(value, str) and value.startswith("="):
        c.data_type = "s"  # กันข้อความถูกตีความเป็นสูตร
    return c


def _sheet_name(group: dict, used: set[str]) -> str:
    r = group["round"]
    base = _BAD.sub("-", f"{thai.thai_date(r['visit_date'])} {r['label']}")[:28]
    name, n = base, 2
    while name in used:
        name, n = f"{base[:26]}-{n}", n + 1
    used.add(name)
    return name


def _table(ws, start_row: int, headers: list[str], rows: list[list]) -> None:
    for j, h in enumerate(headers, 1):
        c = _put(ws, start_row, j, h)
        c.font, c.fill, c.border = Font(bold=True), _HEAD_FILL, _BORDER
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(j)].width = WIDTHS.get(h, 14)
    for i, row in enumerate(rows, start_row + 1):
        for j, v in enumerate(row, 1):
            c = _put(ws, i, j, v)
            if headers[j - 1] in TEXT_COLS:
                c.number_format = "@"  # เก็บเป็นข้อความ ไม่ให้ Excel แปลงเป็นตัวเลข
            c.border, c.alignment = _BORDER, Alignment(vertical="top", wrap_text=True)
    ws.freeze_panes = ws.cell(row=start_row + 1, column=1)
    ws.print_title_rows = f"{start_row}:{start_row}"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.oddFooter.center.text = "หน้า &P / &N"


def build(groups: list[dict], layout: str, booked_text: str = "", content: str = "full") -> io.BytesIO:
    cols = list(columns_for(content))
    wb = Workbook()
    wb.remove(wb.active)
    if layout == "single" or not groups:
        ws = wb.create_sheet("รายชื่อ")
        _put(ws, 1, 1, TITLE).font = Font(bold=True, size=14)
        rows = []
        for gr in groups:
            r = gr["round"]
            when = thai.thai_date(r["visit_date"], weekday=True)
            period = f"{r['label']} {thai.thai_time(r['start_time'])}–{thai.thai_time(r['end_time'])} น."
            rows += [[when, period] + x for x in flat_rows(gr, content)]
        _put(ws, 2, 1, (f"{booked_text} · " if booked_text else "") +
             f"{len(groups)} รอบ · ผู้ต้องขัง {sum(len(x['bookings']) for x in groups)} คน · "
             f"ญาติ {sum(x['relative_count'] for x in groups)} คน")
        _table(ws, 3, ["วันที่", "รอบ", *cols], rows)
    else:
        used: set[str] = set()
        for gr in groups:
            ws = wb.create_sheet(_sheet_name(gr, used))
            _put(ws, 1, 1, TITLE).font = Font(bold=True, size=14)
            _put(ws, 2, 1, gr["title"]).font = Font(bold=True)
            _put(ws, 3, 1, (f"{booked_text} · " if booked_text else "") +
                 f"ผู้ต้องขัง {len(gr['bookings'])} คน · ญาติ {gr['relative_count']} คน")
            _table(ws, 4, cols, flat_rows(gr, content))
            ws.oddHeader.center.text = gr["title"]
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
