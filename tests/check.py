"""Run locally with Python 3.8+ and bash. No VM or external service required."""
from pathlib import Path
import json
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from unittest.mock import patch

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "core/security/telemetry"))
import ingest

sample = (root / 'sample.log').read_text()
body = ingest.payload(sample.splitlines()[::-1])
stream, = body['streams']
assert stream['stream']['host'] == 'lab-security'
assert stream['values'][0][0].endswith('319689931')
assert [json.loads(v)['event_type'] for _, v in stream['values']] == ['url', 'response']
try:
    ingest.payload(['bad'])
except ValueError:
    pass
else:
    raise AssertionError('invalid log accepted')
received = []
class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        received.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
        self.send_response(204)
        self.end_headers()

with HTTPServer(('127.0.0.1', 0), Receiver) as srv:
    t = Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        source = Path(ingest.__file__).read_text().replace('127.0.0.1:3100', f'127.0.0.1:{srv.server_port}')
        with patch.object(sys, 'argv', ['ingest.py', str(root/'sample.log'), '--push']):
            exec(compile(source,'ingest.py','exec'), {'__name__':'__main__'})
    finally:
        srv.shutdown()
        t.join()
assert received == [('/loki/api/v1/push', body)]
for f in [root/'security-operations.json', *(root/'dashboards').glob('*.json')]:
    dashboard = json.loads(f.read_text())
    assert dashboard['panels'] and dashboard['__inputs'], f
    print(dashboard['title'], len(dashboard['panels']))
for d in ['core/scripts','research/scripts','host']:
    for path in (root/d).iterdir():
        if path.is_file():
            subprocess.run(['bash','-n',str(path)],check=True)
print('Offline checks passed')
