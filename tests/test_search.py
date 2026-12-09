import pytest

from app.search import search


@pytest.fixture
def data(conn):
    add = "INSERT INTO prisoners(code, full_name, ptype, grade, ward) VALUES (?, ?, ?, ?, ?)"
    conn.execute(add, ("9900000001", "สมชาย ใจดี", "นักโทษเด็ดขาด", "ชั้นดี", "3"))
    conn.execute(add, ("9900000002", "วิชัย ทองคำ", "นักโทษเด็ดขาด", "ชั้นกลาง", None))
    conn.execute(add, ("9900000003", "สมศักดิ์ ใจดี", "ผู้ต้องขังระหว่าง สอบสวน", "ชั้นดี", None))
    conn.execute(add, ("9900000004", "อนุชา มั่นคง", "นักโทษเด็ดขาด", None, None))
    conn.execute(add, ("9900000005", "ธนากร ศรีสุข", "นักโทษเด็ดขาด", "ชั้นเยี่ยม", "5"))
    rid = conn.execute("SELECT id FROM rounds ORDER BY id LIMIT 1").fetchone()[0]
    conn.execute("INSERT INTO bookings(prisoner_id, round_id, channel) VALUES (5, ?, 'เพจ')", (rid,))
    conn.execute("INSERT INTO bookings(prisoner_id, round_id, channel, status, cancelled_at, cancel_reason) "
                 "VALUES (1, ?, 'เพจ', 'cancelled', datetime('now'), 'ไม่ผ่านเงื่อนไขวินัย')", (rid,))
    return conn


def test_default_rounds_created(conn):
    rows = conn.execute("SELECT visit_date, label, quota FROM rounds ORDER BY visit_date, start_time").fetchall()
    assert len(rows) == 10
    assert tuple(rows[0]) == ("2027-01-18", "แดน 5 รอบเช้า", 80)
    assert rows[-1][0] == "2027-01-22"


def test_search_by_code(data, settings):
    assert [r["code"] for r in search(data, settings, "9900000003")] == ["9900000003"]
    assert len(search(data, settings, "99000000")) == 5


def test_search_by_name_parts(data, settings):
    assert {r["code"] for r in search(data, settings, "ใจดี")} == {"9900000001", "9900000003"}
    assert [r["code"] for r in search(data, settings, "สมชาย  ใจดี")] == ["9900000001"]
    assert search(data, settings, "ไม่มีชื่อนี้") == []


def test_filter_status(data, settings):
    assert {r["code"] for r in search(data, settings, "", "open")} == {"9900000001"}
    assert {r["code"] for r in search(data, settings, "", "booked")} == {"9900000005"}
    assert len(search(data, settings, "", "blocked")) == 3


def test_page_shows_reasons_as_text(staff, data):
    html = staff.get("/?q=99").get_data(as_text=True)
    assert "พบ 5 ราย" in html
    for text in ["เปิดรับจองได้", "ไม่ผ่านเกณฑ์", "จองแล้ว",
                 "ชั้นกลาง ต่ำกว่าเกณฑ์ (ต้องชั้นดีขึ้นไป)",
                 "ประเภท “ผู้ต้องขังระหว่าง สอบสวน” ไม่เปิดรับจอง",
                 "ยังไม่ระบุชั้น (ต้องชั้นดีขึ้นไป)",
                 "จองแล้ว: แดน 5 รอบเช้า จันทร์ 18 ม.ค. 2570",
                 "เคยถูกยกเลิกการจองเพราะไม่ผ่านเงื่อนไขวินัย — จองใหม่ได้"]:
        assert text in html, text


def test_page_mobile_card_labels(staff, data):
    html = staff.get("/?q=สมชาย").get_data(as_text=True)
    assert 'data-label="สถานะ"' in html and 'data-label="เหตุผล / หมายเหตุ"' in html
    assert 'name="viewport"' in html


def test_page_status_filter_and_empty(staff, data):
    html = staff.get("/?status=booked").get_data(as_text=True)
    assert "พบ 1 ราย" in html and "ธนากร" in html and "วิชัย" not in html
    assert "ไม่พบผู้ต้องขัง" in staff.get("/?q=zzz").get_data(as_text=True)


def test_bad_status_and_page_ignored(staff, data):
    assert staff.get("/?status=xxx&page=abc").status_code == 200


def test_pagination(staff, conn):
    for i in range(60):
        conn.execute("INSERT INTO prisoners(code, full_name, ptype) VALUES (?, ?, 'ผู้ต้องขังระหว่าง สอบสวน')",
                     (f"99{i:08d}", f"ทดสอบ {i:02d}"))
    html = staff.get("/?page=2").get_data(as_text=True)
    assert "หน้า 2/2" in html and "ก่อนหน้า" in html


def test_html_escaped(staff, conn):
    conn.execute("INSERT INTO prisoners(code, full_name, ptype) VALUES ('9900000099', '<script>x</script>', 'ผู้ต้องขังระหว่าง สอบสวน')")
    html = staff.get("/?q=script").get_data(as_text=True)
    assert "<script>x" not in html and "&lt;script&gt;" in html


def test_detail_panel(staff, data, conn):
    # ไม่มีคำค้น: ไม่มีแผง · มีคำค้น: เลือกคนแรก · ?sel= เลือกคนที่กด
    assert 'id="detail"' not in staff.get("/").get_data(as_text=True)
    pid = conn.execute("SELECT id FROM prisoners WHERE code = '9900000001'").fetchone()[0]
    html = staff.get(f"/?q=99&sel={pid}").get_data(as_text=True)
    panel = html[html.index('id="detail"'):html.index("</aside>")]
    assert "9900000001" in panel and "เปิดรับจองได้" in panel
    assert "รอบที่เปิดรับจอง" in panel and "จองแล้ว 0/" in panel and f"/bookings/new/{pid}" in panel
    assert 'class="st-open sel"' in html
    assert f"sel={pid}" in html  # กดชื่อในตารางเพื่อเลือก
    assert 'id="detail"' in staff.get("/?q=99&sel=abc").get_data(as_text=True)
