"""Exercise the shipped proxy chain on loopback with scaled body limits."""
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


class Sink(BaseHTTPRequestHandler):
    def do_PUT(self):
        size = len(self.rfile.read(int(self.headers['Content-Length'])))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(f'{self.path}:{size}'.encode())


def config(outer, inner, backend):
    edge = (ROOT / 'nginx/9drive.conf.example').read_text()
    # Omit the redirect and TLS termination in the local fixture.
    edge = edge[:edge.index('server {')] + edge[edge.rindex('server {'):]
    edge = re.sub(r'    ssl_.*\n', '', edge).replace('TAILSCALE_IPV4:443 ssl', f'127.0.0.1:{outer}')
    edge = edge.replace(':5173;', f':{inner};')
    front = (ROOT / '9drive/frontend/nginx.conf').read_text()
    front = front.replace('listen 80;', f'listen 127.0.0.1:{inner};').replace('backend:4000', f'127.0.0.1:{backend}')
    servers = (edge + front).replace('/var/log/nginx/access.log', 'access.log')
    return ('daemon off; master_process off; pid nginx.pid; error_log stderr crit; events {} '
            'http { client_body_temp_path body; proxy_temp_path proxy; '
            + servers.replace('5121m', '1k').replace('16g', '4k') + '}')


class ProcessingIngress(unittest.TestCase):
    def test_output_limit_and_prefix(self):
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
        for port in (inner, outer):
            for path, size, status in [(OUTPUT, 4096, 200), (OUTPUT, 4097, 413),
                                       ('/api/uploads', 1025, 413), ('/api/uploads', 1024, 200),
                                       (OUTPUT + '/extra', 1025, 413)]:
                with self.subTest(port=port, path=path, size=size):
                    client = HTTPConnection('127.0.0.1', port, timeout=3)
                    try:
                        client.request('PUT', path, b'x' * size)
                        response = client.getresponse()
                        self.assertEqual(response.status, status)
                        if status == 200:
                            self.assertEqual(response.read(), f'{path[4:]}:{size}'.encode())
                    finally:
                        client.close()


if __name__ == '__main__':
    unittest.main()
