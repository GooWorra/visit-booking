import tomllib
from datetime import date

import pytest

from app import config as config_mod
from app.config import ConfigError


def raw():
    with open(config_mod.DEFAULT_PATH, "rb") as f:
        return tomllib.load(f)


def test_default_settings_match_brief(settings):
    s = settings
    assert s.grade_order == ("ชั้นเยี่ยม", "ชั้นดีมาก", "ชั้นดี", "ชั้นกลาง", "ชั้นต้องปรับปรุง", "ชั้นต้องปรับปรุงมาก")
    assert s.grade_minimum == "ชั้นดี"
    assert s.open_types == ("นักโทษเด็ดขาด",)
    # สะกดตามไฟล์ Excel จริง (ตรวจ 8 ธ.ค. 2569)
    assert s.prisoner_types == ("นักโทษเด็ดขาด", "ผู้ต้องขังระหว่าง อุทธรณ์-ฎีกา",
                                "ผู้ต้องขังระหว่าง ไต่สวน-พิจารณา", "ผู้ต้องขังระหว่าง สอบสวน")
    assert s.quota_per_round == 80 and s.max_relatives == 5
    assert s.channels == ("ที่เรือนจำ", "โทรศัพท์", "เพจ")
    assert s.wards == ("2", "3", "4", "5", "7", "8", "9", "10")
    assert s.round_start == date(2027, 1, 18) and s.round_end == date(2027, 1, 22)
    assert [(p.label, p.start, p.end) for p in s.periods] == [
        ("รอบเช้า", "08:30", "11:00"), ("รอบบ่าย", "12:30", "15:00")]
    assert "อื่น ๆ" in s.cancel_reasons and s.discipline_reason == "ไม่ผ่านเงื่อนไขวินัย"
    assert s.relative_titles == ("นาย", "นาง", "นส.", "ดช.", "ดญ.", "ไม่ระบุ")


def test_grade_rank(settings):
    assert settings.grade_rank("ชั้นเยี่ยม") == 0
    assert settings.grade_rank("ไม่มี") is None


@pytest.mark.parametrize("mutate, msg", [
    (lambda r: r["grades"].update(minimum="ชั้นพิเศษ"), "grades.minimum"),
    (lambda r: r["prisoner_types"].update(open_for_booking=["ไม่มีประเภทนี้"]), "ไม่รู้จัก"),
    (lambda r: r["booking"].update(quota_per_round=0), "quota_per_round"),
    (lambda r: r["booking"].update(discipline_reason="x"), "discipline_reason"),
    (lambda r: r["wards"].update(available=["2", "2"]), "ซ้ำ"),
    (lambda r: r["rounds"].update(end_date="2027-01-01"), "end_date"),
    (lambda r: r["rounds"].update(start_date="18/01/2570"), "YYYY-MM-DD"),
    (lambda r: r.pop("security"), "security"),
])
def test_invalid_config_rejected(mutate, msg):
    r = raw()
    mutate(r)
    with pytest.raises(ConfigError, match=msg):
        config_mod.parse(r)


def test_load_from_env(tmp_path, monkeypatch):
    text = config_mod.DEFAULT_PATH.read_text(encoding="utf-8").replace(
        'minimum = "ชั้นดี"', 'minimum = "ชั้นกลาง"')
    p = tmp_path / "s.toml"
    p.write_text(text, encoding="utf-8")
    monkeypatch.setenv("VISIT_SETTINGS", str(p))
    assert config_mod.load().grade_minimum == "ชั้นกลาง"
