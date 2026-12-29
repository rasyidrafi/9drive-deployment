"""Exercise the shipped proxy chain on loopback with a single metadata limit."""
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = '/api/worker/v2/processing/jobs/job/output/preview.mp4'
MIB = 1 << 20


class Sink(BaseHTTPRequestHandler):
    def do_POST(self):
        size = int(self.headers['Content-Length'])
        self.rfile.read(size)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(f'{self.path}:{size}'.encode())

    do_PUT = do_POST


def config(outer, inner, backend):
    edge = (ROOT / 'nginx/9drive.conf.example').read_text()
    # Omit the redirect and TLS termination in the local fixture.
    edge = edge[:edge.index('server {')] + edge[edge.rindex('server {'):]
    edge = re.sub(r'    ssl_.*\n', '', edge).replace('TAILSCALE_IPV4:443 ssl', f'127.0.0.1:{outer}')
    edge = edge.replace(':5173;', f':{inner};')
    front = (ROOT / '9drive/frontend/nginx.conf').read_text()
    front = front.replace('listen 80;', f'listen 127.0.0.1:{inner};').replace('backend:4000', f'127.0.0.1:{backend}')
    servers = (edge + front).replace('/var/log/nginx/access.log', 'access.log')
    if re.findall(r'client_max_body_size\s+([^;]+);', servers) != ['1m', '1m']:
        raise AssertionError('each proxy needs exactly one metadata limit')
    return ('daemon off; master_process off; pid nginx.pid; error_log stderr crit; events {} '
            'http { client_body_temp_path body; proxy_temp_path proxy; '
            + servers + '}')


class ProcessingIngress(unittest.TestCase):
    def start_loopback_proxies(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        api = self.enterContext(HTTPServer(('127.0.0.1', 0), Sink))
        threading.Thread(target=api.serve_forever, daemon=True).start()
        self.addCleanup(api.shutdown)
        with socket.socket() as a, socket.socket() as b:
            for sock in (a, b):
                sock.bind(('127.0.0.1', 0))
            outer, inner = a.getsockname()[1], b.getsockname()[1]
            Path(tmp, 'nginx.conf').write_text(config(outer, inner, api.server_port))
        nginx = shutil.which('nginx') or '/usr/sbin/nginx'
        process = subprocess.Popen([nginx, '-p', tmp + '/', '-c', 'nginx.conf', '-e', 'stderr'])
        self.addCleanup(process.wait, timeout=5)
        self.addCleanup(process.terminate)
        for _ in range(100):
            self.assertIsNone(process.poll())
            try:
                socket.create_connection(('127.0.0.1', outer), timeout=1).close()
                break
            except OSError:
                time.sleep(.01)
        return inner, outer

    def test_metadata_limit_has_no_upload_or_worker_exceptions(self):
        for port in self.start_loopback_proxies():
            for method, path, size, status in [
                ('POST', '/api/uploads/init', 512, 200),
                ('POST', '/api/worker/v2/processing/claim', 1024, 200),
                ('PUT', OUTPUT, MIB + 1, 413),
                ('PUT', '/api/uploads', MIB + 1, 413),
                ('POST', '/api/worker/v2/compression/jobs/x/output', MIB + 1, 413),
                ('POST', '/api/worker/v2/media/jobs/x/output', MIB + 1, 413),
            ]:
                with self.subTest(port=port, path=path, size=size):
                    client = HTTPConnection('127.0.0.1', port, timeout=3)
                    try:
                        body = b'x' * size if status == 200 else None
                        client.request(method, path, body, headers={'Content-Length': str(size)})
                        response = client.getresponse()
                        self.assertEqual(response.status, status)
                        if status == 200:
                            self.assertEqual(response.read(), f'{path[4:]}:{size}'.encode())
                    finally:
                        client.close()


if __name__ == '__main__':
    unittest.main()
