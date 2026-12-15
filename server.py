"""
本機查詢伺服器：提供查詢網頁，並讓網頁上的「更新資料」按鈕可以抓最新保證金。

用法：python server.py   （或雙擊「啟動保證金查詢.bat」）
只在本機 127.0.0.1 上執行，關閉視窗即停止。
"""
import json
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import update_margin

HOST, PORT = "127.0.0.1", 8765
URL = f"http://{HOST}:{PORT}/"
_lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def do_GET(self):
        if self.path.split("?")[0].split("#")[0] in ("/", "/index.html"):
            if not update_margin.OUTPUT.exists():
                update_margin.build()
            self._send(200, update_margin.OUTPUT.read_text(encoding="utf-8"), "text/html; charset=utf-8")
        elif self.path == "/api/ping":
            self._json(200, {"ok": True})
        else:
            self._send(404, "Not found", "text/plain; charset=utf-8")

    def do_POST(self):
        if self.path != "/api/update":
            return self._send(404, "Not found", "text/plain; charset=utf-8")
        # 只接受本頁發出的請求，避免其他網站觸發
        origin = self.headers.get("Origin")
        if origin and origin.rstrip("/") not in (URL.rstrip("/"), f"http://localhost:{PORT}"):
            return self._json(403, {"ok": False, "error": "來源不允許"})
        if not _lock.acquire(blocking=False):
            return self._json(409, {"ok": False, "error": "正在更新中，請稍候"})
        try:
            data = update_margin.build()
            self._json(200, {"ok": True, "data": data})
        except Exception as e:
            self._json(500, {"ok": False, "error": f"更新失敗：{e}"})
        finally:
            _lock.release()

    def log_message(self, fmt, *args):
        if self.command == "POST":
            print("[更新請求]", fmt % args)


def main():
    try:
        server = ThreadingHTTPServer((HOST, PORT), Handler)
    except OSError:
        # 已經有一個在跑了，直接開網頁
        print(f"伺服器已在執行中，開啟 {URL}")
        webbrowser.open(URL)
        return
    print(f"期貨保證金查詢已啟動：{URL}")
    print("關閉這個視窗即可停止。")
    if "--no-browser" not in sys.argv:
        webbrowser.open(URL)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
