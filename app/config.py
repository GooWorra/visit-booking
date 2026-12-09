"""โหลดและตรวจไฟล์ตั้งค่า config/settings.toml"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PATH = ROOT / "config" / "settings.toml"


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Period:
    key: str
    label: str
    start: str
    end: str


@dataclass(frozen=True)
class Settings:
    idle_timeout_minutes: int
    grade_order: tuple[str, ...]
    grade_minimum: str
    prisoner_types: tuple[str, ...]
    open_types: tuple[str, ...]
    quota_per_round: int
    max_relatives: int
    channels: tuple[str, ...]
    cancel_reasons: tuple[str, ...]
    discipline_reason: str
    note_required_reason: str
    relative_titles: tuple[str, ...]
    wards: tuple[str, ...]
    round_start: date
    round_end: date
    periods: tuple[Period, ...]
    backup_dir: str = ""          # ว่าง = <โฟลเดอร์ฐานข้อมูล>/backups
    backup_min_free_mb: int = 2048
    backup_max_age_hours: int = 36
    round_labels: dict = field(default_factory=dict)  # {"YYYY-MM-DD": {period_key: ชื่อรอบ}}

    def round_label(self, d: date, p: Period) -> str:
        """ชื่อรอบของวันนั้น (rounds.labels) ไม่ระบุ = ชื่อรอบปกติ"""
        return self.round_labels.get(d.isoformat(), {}).get(p.key, p.label)

    def grade_rank(self, grade: str) -> int | None:
        """0 = สูงสุด, None = ไม่รู้จัก"""
        try:
            return self.grade_order.index(grade)
        except ValueError:
            return None


def _req(d: dict, key: str, where: str):
    if key not in d:
        raise ConfigError(f"ไฟล์ตั้งค่าขาด {where}.{key}")
    return d[key]


def _str_list(d: dict, key: str, where: str) -> tuple[str, ...]:
    v = _req(d, key, where)
    if not isinstance(v, list) or not v or not all(isinstance(x, str) and x.strip() for x in v):
        raise ConfigError(f"{where}.{key} ต้องเป็นรายการข้อความที่ไม่ว่าง")
    if len(set(v)) != len(v):
        raise ConfigError(f"{where}.{key} มีค่าซ้ำ")
    return tuple(v)


def _pos_int(d: dict, key: str, where: str) -> int:
    v = _req(d, key, where)
    if not isinstance(v, int) or isinstance(v, bool) or v < 1:
        raise ConfigError(f"{where}.{key} ต้องเป็นจำนวนเต็มบวก")
    return v


def parse(raw: dict) -> Settings:
    sec = _req(raw, "security", "")
    grades = _req(raw, "grades", "")
    types = _req(raw, "prisoner_types", "")
    bk = _req(raw, "booking", "")
    rel = _req(raw, "relatives", "")
    wards = _req(raw, "wards", "")
    rounds = _req(raw, "rounds", "")

    order = _str_list(grades, "order", "grades")
    minimum = _req(grades, "minimum", "grades")
    if minimum not in order:
        raise ConfigError(f"grades.minimum '{minimum}' ไม่อยู่ใน grades.order")

    all_types = _str_list(types, "all", "prisoner_types")
    open_types = _str_list(types, "open_for_booking", "prisoner_types")
    unknown = [t for t in open_types if t not in all_types]
    if unknown:
        raise ConfigError(f"prisoner_types.open_for_booking มีประเภทที่ไม่รู้จัก: {', '.join(unknown)}")

    reasons = _str_list(bk, "cancel_reasons", "booking")
    for key in ("discipline_reason", "note_required_reason"):
        if _req(bk, key, "booking") not in reasons:
            raise ConfigError(f"booking.{key} ต้องอยู่ใน booking.cancel_reasons")

    try:
        start = date.fromisoformat(_req(rounds, "start_date", "rounds"))
        end = date.fromisoformat(_req(rounds, "end_date", "rounds"))
    except (TypeError, ValueError) as e:
        raise ConfigError("rounds.start_date/end_date ต้องเป็นรูปแบบ YYYY-MM-DD") from e
    if end < start:
        raise ConfigError("rounds.end_date ต้องไม่ก่อน start_date")
    periods = []
    for p in _req(rounds, "periods", "rounds"):
        per = Period(*(str(_req(p, k, "rounds.periods")) for k in ("key", "label", "start", "end")))
        if per.end <= per.start:
            raise ConfigError(f"รอบ {per.label}: เวลาสิ้นสุดต้องหลังเวลาเริ่ม")
        periods.append(per)
    if not periods:
        raise ConfigError("ต้องมีอย่างน้อย 1 รอบใน rounds.periods")
    keys = {p.key for p in periods}
    labels: dict = {}
    raw_labels = rounds.get("labels", {})
    if not isinstance(raw_labels, dict):
        raise ConfigError("rounds.labels ต้องเป็นตาราง วันที่ = { key = ชื่อรอบ }")
    for day, per_day in raw_labels.items():
        try:
            day_iso = date.fromisoformat(day).isoformat()
        except ValueError as e:
            raise ConfigError(f"rounds.labels: วันที่ {day!r} ต้องเป็นรูปแบบ YYYY-MM-DD") from e
        if not isinstance(per_day, dict):
            raise ConfigError(f"rounds.labels.{day} ต้องเป็น {{ key = ชื่อรอบ }}")
        for k, v in per_day.items():
            if k not in keys:
                raise ConfigError(f"rounds.labels.{day}: ไม่มีรอบ key {k!r} (มี {', '.join(sorted(keys))})")
            if not isinstance(v, str) or not " ".join(v.split()):
                raise ConfigError(f"rounds.labels.{day}.{k} ต้องเป็นข้อความที่ไม่ว่าง")
        labels[day_iso] = {k: " ".join(v.split()) for k, v in per_day.items()}

    bkp = raw.get("backup", {})
    bdir = bkp.get("dir", "")
    if not isinstance(bdir, str):
        raise ConfigError("backup.dir ต้องเป็นข้อความ")
    bextra = {k: _pos_int(bkp, k2, "backup") for k, k2 in
              (("backup_min_free_mb", "min_free_mb"), ("backup_max_age_hours", "max_age_hours")) if k2 in bkp}

    return Settings(
        idle_timeout_minutes=_pos_int(sec, "idle_timeout_minutes", "security"),
        grade_order=order,
        grade_minimum=minimum,
        prisoner_types=all_types,
        open_types=open_types,
        quota_per_round=_pos_int(bk, "quota_per_round", "booking"),
        max_relatives=_pos_int(bk, "max_relatives", "booking"),
        channels=_str_list(bk, "channels", "booking"),
        cancel_reasons=reasons,
        discipline_reason=bk["discipline_reason"],
        note_required_reason=bk["note_required_reason"],
        relative_titles=_str_list(rel, "titles", "relatives"),
        wards=_str_list(wards, "available", "wards"),
        round_start=start,
        round_end=end,
        periods=tuple(periods),
        round_labels=labels,
        backup_dir=bdir.strip(),
        **bextra,
    )


def load(path: str | os.PathLike | None = None) -> Settings:
    path = Path(path or os.environ.get("VISIT_SETTINGS") or DEFAULT_PATH)
    with open(path, "rb") as f:
        try:
            raw = tomllib.load(f)
        except tomllib.TOMLDecodeError as e:
            raise ConfigError(f"อ่านไฟล์ตั้งค่าไม่ได้: {e}") from e
    return parse(raw)
