from datetime import date

from app.thai import thai_date, thai_time


def test_thai_date_buddhist_year():
    assert thai_date("2027-01-18") == "18 ม.ค. 2570"
    assert thai_date(date(2026, 12, 31)) == "31 ธ.ค. 2569"
    assert thai_date("2027-01-18", weekday=True) == "จันทร์ 18 ม.ค. 2570"
    assert thai_date(None) == "-"


def test_thai_time():
    assert thai_time("08:30") == "08.30"
