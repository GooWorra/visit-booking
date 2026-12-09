from app.fake_data import DEMO_PASSWORD, FAKE_PREFIX, has_real_data, seed
from app.search import search
from conftest import login


def test_seed_counts_and_rules(conn, settings):
    st = seed(conn, settings, n=300)
    assert st["prisoners"] == 300 and st["bookings"] > 30 and st["cancelled"] > 0 and st["locks"] > 0
    codes = [r[0] for r in conn.execute("SELECT code FROM prisoners")]
    assert len(set(codes)) == 300
    assert all(len(c) == 10 and c.isdigit() and c.startswith(FAKE_PREFIX) for c in codes)
    assert not has_real_data(conn)
    # โควตาไม่เกิน, ญาติ 1–5 คน, ผู้ประสานงานหลัก 1 คนต่อการจอง
    assert conn.execute("SELECT max(n) FROM (SELECT count(*) n FROM bookings WHERE status='active' "
                        "GROUP BY round_id)").fetchone()[0] <= settings.quota_per_round
    assert conn.execute("SELECT min(n), max(n) FROM (SELECT count(*) n FROM relatives GROUP BY booking_id)"
                        ).fetchone()[:] == (1, 5)
    assert conn.execute("SELECT count(*) FROM bookings b WHERE (SELECT count(*) FROM relatives r "
                        "WHERE r.booking_id=b.id AND r.is_primary=1) <> 1").fetchone()[0] == 0
    # ผู้ต้องขังไม่มีคอลัมน์เลขบัตรประชาชน · ญาติมีได้ (ไม่บังคับ) และเลขปลอมขึ้นต้นด้วย 0 หลักตรวจสอบถูก
    cols = {r[1] for r in conn.execute("PRAGMA table_info(prisoners)")}
    assert not any("national" in c or "citizen" in c or "id_card" in c for c in cols)
    from app.relatives import nid_checksum_ok
    nids = [r[0] for r in conn.execute("SELECT national_id FROM relatives")]
    filled = [n for n in nids if n]
    assert filled and len(filled) < len(nids)
    assert all(n.startswith("0") and len(n) == 13 and nid_checksum_ok(n) for n in filled)


def test_seed_is_deterministic(tmp_path, settings):
    from app import migrate
    from app.db import connect
    out = []
    for name in ("a.db", "b.db"):
        c = connect(tmp_path / name)
        migrate.upgrade(c)
        seed(c, settings, n=50, rng_seed=7)
        out.append([tuple(r) for r in c.execute("SELECT code, full_name, grade FROM prisoners ORDER BY code")])
    assert out[0] == out[1]


def test_seed_covers_every_status(conn, settings):
    seed(conn, settings, n=300)
    found = {r["elig"].status for r in search(conn, settings, "")}
    assert found == {"open", "blocked", "booked"}
    reasons = " ".join(x for r in search(conn, settings, "", "blocked") for x in r["elig"].reasons)
    assert "ไม่เปิดรับจอง" in reasons and "ยังไม่ระบุชั้น" in reasons and "ต่ำกว่าเกณฑ์" in reasons


def test_has_real_data_detects_non_fake(conn):
    conn.execute("INSERT INTO prisoners(code, full_name, ptype) VALUES ('1234567890','x','y')")
    assert has_real_data(conn)


def test_demo_login_after_seed(conn, settings, client):
    seed(conn, settings, n=20)
    assert login(client, "demo-admin", DEMO_PASSWORD).status_code == 302
    assert client.get("/settings/").status_code == 200
