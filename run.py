"""รันเซิร์ฟเวอร์ด้วย Waitress: python run.py [--host 0.0.0.0] [--port 8080]"""
import argparse

from waitress import serve

from app import create_app, logsafe

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1", help="ใช้ 0.0.0.0 เพื่อให้เครื่องอื่นในเครือข่ายภายในเข้าได้")
    ap.add_argument("--port", type=int, default=8080)
    a = ap.parse_args()
    logsafe.install()
    print(f"เปิดใช้งานที่ http://{a.host}:{a.port}")
    serve(create_app(), host=a.host, port=a.port, threads=4)
