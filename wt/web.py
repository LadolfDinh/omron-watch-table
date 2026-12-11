"""Web server (chi doc): giao dien + JSON API cho watch table.

GET /                      giao dien (ui/index.html)
GET /api/meta              thong tin du an + danh sach dia chi (tinh)
GET /api/values            gia tri hien tai + trang thai ket noi
GET /api/events?after=SEQ  thay doi sau SEQ
"""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

UI_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'ui', 'index.html')


def make_handler(store, meta):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, body, ctype):
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj):
            self._send(200, json.dumps(obj, ensure_ascii=False).encode('utf-8'), 'application/json; charset=utf-8')

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path in ('/', '/index.html'):
                with open(UI_FILE, 'rb') as f:
                    self._send(200, f.read(), 'text/html; charset=utf-8')
            elif u.path == '/api/meta':
                self._json(meta)
            elif u.path == '/api/values':
                self._json(store.snapshot())
            elif u.path == '/api/events':
                after = int(q.get('after', ['0'])[0] or 0)
                limit = int(q.get('limit', ['500'])[0] or 500)
                self._json({'seq': store.seq, 'events': store.events_after(after, limit)})
            else:
                self._send(404, b'not found', 'text/plain')

    return Handler


class _Server(ThreadingHTTPServer):
    # Tren Windows SO_REUSEADDR cho phep 2 server bind cung cong (khong bao loi, request chia ngau nhien):
    # tat di de phien thu hai bao "cong dang ban".
    allow_reuse_address = os.name != 'nt'


def serve(store, meta, host='127.0.0.1', port=8765):
    httpd = _Server((host, port), make_handler(store, meta))
    httpd.daemon_threads = True
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd
