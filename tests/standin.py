"""A stand-in of the API on 127.0.0.1: each test sets what it answers and reads what it was asked."""
import gzip
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class StandIn:
    def __init__(self):
        self.asked = []  # (path with query, headers)
        self.answers = []  # (status, body bytes or JSON, headers), one per call, the last one kept
        self.delay = 0.0
        stand_in = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                stand_in.asked.append((self.path, dict(self.headers)))
                status, body, headers = stand_in.answers.pop(0) if len(stand_in.answers) > 1 else stand_in.answers[0]
                if stand_in.delay:
                    threading.Event().wait(stand_in.delay)
                raw = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                headers = dict(headers)
                if "gzip" in (self.headers.get("Accept-Encoding") or "") and not headers.pop("plain", False):
                    raw = gzip.compress(raw)
                    self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Type", headers.pop("Content-Type", "application/json"))
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                try:
                    self.wfile.write(raw)
                except OSError:
                    pass

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, *answers):
        self.answers = [a if isinstance(a, tuple) and len(a) == 3 else (a[0], a[1], {}) for a in answers]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
