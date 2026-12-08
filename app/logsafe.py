"""กรอง log ของบริการ (instance/logs/service.log) ไม่ให้มีข้อมูลส่วนบุคคล

ตัวเลขยาว 6 หลักขึ้นไป (รหัสผู้ต้องขัง เบอร์โทร) ถูกแทนด้วย [ตัด] และไม่บันทึก traceback ที่อาจมีค่าข้อมูล
บันทึกเฉพาะประเภทข้อผิดพลาดและไฟล์/บรรทัดที่เกิด เพื่อใช้แก้ปัญหา
"""
from __future__ import annotations

import logging
import re
import traceback

_DIGITS = re.compile(r"\d[\d\- ]{4,}\d")


def redact(text: str) -> str:
    return _DIGITS.sub("[ตัด]", text)


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = redact(record.getMessage())
        if record.exc_info and record.exc_info[1] is not None:
            exc = record.exc_info[1]
            tb = traceback.extract_tb(exc.__traceback__)
            where = f"{tb[-1].filename}:{tb[-1].lineno}" if tb else "?"
            msg += f" | {type(exc).__name__} ที่ {where}"
        record.msg, record.args, record.exc_info, record.exc_text = msg, (), None, None
        return True


def install() -> None:
    """ใช้กับเซิร์ฟเวอร์จริง (run.py): ใส่ตัวกรองให้ทุก handler ของ root logger"""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for h in logging.getLogger().handlers:
        h.addFilter(RedactFilter())
