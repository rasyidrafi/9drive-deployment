"""Exercise the shipped proxy chain on loopback with scaled body limits."""
from hashlib import sha256
import os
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
TEN_GIB = 10 * (1 << 30)


class Sink(BaseHTTPRequestHandler):
    def do_PUT(self):
        size = int(self.headers['Content-Length'])
        remaining = size
        digest = sha256()
        while remaining:
            block = self.rfile.read(min(remaining, MIB))
            if not block:
                self.send_error(400)
                return
            digest.update(block)
            remaining -= len(block)
        self.send_response(200)
        self.end_headers()
        proof = f':{digest.hexdigest()}' if size == TEN_GIB else ''
        self.wfile.write(f'{self.path}:{size}{proof}'.encode())


def config(outer, inner, backend, *, scaled):
    edge = (ROOT / 'nginx/9drive.conf.example').read_text()
    # Omit the redirect and TLS termination in the local fixture.
    edge = edge[:edge.index('server {')] + edge[edge.rindex('server {'):]
    edge = re.sub(r'    ssl_.*\n', '', edge).replace('TAILSCALE_IPV4:443 ssl', f'127.0.0.1:{outer}')
    edge = edge.replace(':5173;', f':{inner};')
    front = (ROOT / '9drive/frontend/nginx.conf').read_text()
    front = front.replace('listen 80;', f'listen 127.0.0.1:{inner};').replace('backend:4000', f'127.0.0.1:{backend}')
    servers = (edge + front).replace('/var/log/nginx/access.log', 'access.log')
    if servers.count('client_max_body_size 10241m;') != 2:
        raise AssertionError('both proxies must reserve 10 GiB plus framing headroom')
    if scaled:
        servers = servers.replace('10241m', '1k').replace('16g', '4k')
    return ('daemon off; master_process off; pid nginx.pid; error_log stderr crit; events {} '
            'http { client_body_temp_path body; proxy_temp_path proxy; '
            + servers + '}')


class ProcessingIngress(unittest.TestCase):
    def start_loopback_proxies(self, *, scaled):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        api = self.enterContext(HTTPServer(('127.0.0.1', 0), Sink))
        threading.Thread(target=api.serve_forever, daemon=True).start()
        self.addCleanup(api.shutdown)
        with socket.socket() as a, socket.socket() as b:
            for sock in (a, b):
                sock.bind(('127.0.0.1', 0))
            outer, inner = a.getsockname()[1], b.getsockname()[1]
            Path(tmp, 'nginx.conf').write_text(config(outer, inner, api.server_port, scaled=scaled))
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

    def test_output_limit_and_prefix(self):
        inner, outer = self.start_loopback_proxies(scaled=True)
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


    @unittest.skipUnless(os.environ.get('NINE_DRIVE_TEST_10_GIB') == '1', 'opt-in 10 GiB loopback transfer')
    def test_real_10_gib_proxy_transfer(self):
        _, outer = self.start_loopback_proxies(scaled=False)
        client = HTTPConnection('127.0.0.1', outer, timeout=20)
        try:
            zeroes = bytes(MIB)
            client.request('PUT', '/api/uploads', (zeroes for _ in range(TEN_GIB // MIB)),
                           headers={'Content-Length': str(TEN_GIB)})
            response = client.getresponse()
            self.assertEqual(response.status, 200)
            digest = '732377e7f4a2abdc13ddfa1eb4c9c497fd2a2b294674d056cf51581b47dd586d'
            self.assertEqual(response.read(), f'/uploads:{TEN_GIB}:{digest}'.encode())
        finally:
            client.close()
        client = HTTPConnection('127.0.0.1', outer, timeout=3)
        try:
            client.request('PUT', '/api/uploads', headers={'Content-Length': str(TEN_GIB + MIB + 1)})
            self.assertEqual(client.getresponse().status, 413)
        finally:
            client.close()


if __name__ == '__main__':
    unittest.main()
