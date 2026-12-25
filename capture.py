"""Minimal OTLP/HTTP receiver: stores every request body unchanged.

POST <prefix>/v1/{traces,logs,metrics} is written to OUT/<prefix>/<signal>-<n>.pb, so a workload that exports to
http://127.0.0.1:PORT/<config>/<workload> leaves its raw protobuf payloads in OUT/<config>/<workload>/.
Only protobuf without compression is accepted (the Python exporter's default).

    python capture.py OUT [PORT]
"""
import itertools, pathlib, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OUT = pathlib.Path(sys.argv[1])
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 4399
_seq, _lock = itertools.count(), threading.Lock()


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        prefix, _, signal = self.path.strip('/').rpartition('/v1/')
        body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        if signal not in ('traces', 'logs', 'metrics') or self.headers.get('Content-Encoding', 'identity') != 'identity':
            self.send_response(400); self.end_headers(); return
        d = OUT / prefix
        d.mkdir(parents=True, exist_ok=True)
        with _lock:
            (d / f'{signal}-{next(_seq):05d}.pb').write_bytes(body)
        self.send_response(200)
        self.send_header('Content-Type', 'application/x-protobuf')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def log_message(self, *a):
        pass


if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', PORT), H).serve_forever()
