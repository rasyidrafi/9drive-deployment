#!/usr/bin/env python3
"""Install tested CPU workers for a single deployment owner, without printing credentials."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
WORKER = ROOT / '9drive/worker'
DATA = Path.home() / '.local/share/9drive'
PY = DATA / 'runtime/bin/python'
UNIT = '9drive-builtins.service'
FACE_UNIT = '9drive-face.service'
SYSTEM = ['systemctl', '--user']
BACKEND = ['docker', 'compose', 'exec', '-T', 'backend', 'node']


def output(cmd, cwd=ROOT, data=None):
    return subprocess.check_output(cmd, cwd=cwd, input=data, text=True)


def write_workers(rows, *, release, face):
    filename = 'face-credentials.json' if face else 'credentials.json'
    selected = [row for row in rows if (row['grant']['task'] == 'face.analysis') == face]
    if not selected or (face and len(selected) != 1):
        raise SystemExit('Expected one face worker and at least one non-face worker.')
    with tempfile.NamedTemporaryFile(mode='w', dir=DATA, delete=False) as file:
        json.dump(selected, file)
    os.replace(file.name, DATA / filename)
    service = Path.home() / '.config/systemd/user' / (FACE_UNIT if face else UNIT)
    service.parent.mkdir(exist_ok=True, parents=True)
    unit = (ROOT / 'ops/builtins/worker.service').read_text()
    values = {'RELEASE': release.name, 'CREDENTIALS': filename, 'CPU': '200%' if face else '600%',
              'MEMORY': '2G' if face else '10G', 'THREADS': '1' if face else '2'}
    for key, value in values.items():
        unit = unit.replace(f'@{key}@', value)
    service.write_text(unit)
    return service


def install_clock():
    units = Path.home() / '.config/systemd/user'
    units.mkdir(exist_ok=True, parents=True)
    context = output(['docker', 'context', 'show']).strip()
    backend = output(['docker', 'inspect', '-f', '{{.Name}}', output(['docker', 'compose', 'ps', '-q', 'backend']).strip()]).strip().lstrip('/')
    for suffix in ['service', 'timer']:
        source = ROOT / f'ops/builtins/clock.{suffix}'
        target = units / f'9drive-cloud-clock.{suffix}'
        target.write_text(source.read_text().replace('@CONTEXT@', context).replace('@BACKEND@', backend))
    subprocess.run(SYSTEM + ['daemon-reload'], check=True)
    subprocess.run(SYSTEM + ['enable', '--now', '9drive-cloud-clock.timer'], check=True)


def install():
    parser = argparse.ArgumentParser()
    parser.add_argument('--owner', help='Administrator UUID; mandatory if multiple admins are active')
    parser.add_argument('--enable', action='store_true', help='Enable the installed grants, including previously paused workers')
    parser.add_argument('--cloud-clock-only', action='store_true', help='Install only the external clock, without model workers')
    args = parser.parse_args()
    if args.cloud_clock_only and (args.enable or args.owner):
        parser.error('--cloud-clock-only does not provision model workers')
    os.umask(0o077)
    mode = output(BACKEND + ['-p', 'process.env.WORKER_MODE']).strip()
    if mode not in ('hybrid', 'builtin-only'):
        raise SystemExit('Managed executors require WORKER_MODE=hybrid or builtin-only.')
    if args.cloud_clock_only:
        if output(BACKEND + ['-p', 'process.env.AI_CLOUD_CLOCK']).strip() != 'external':
            raise SystemExit('Set AI_CLOUD_CLOCK=external before installing the external clock.')
        install_clock()
        return
    DATA.mkdir(parents=True, exist_ok=True)
    if not PY.is_file():
        raise SystemExit('Prepare ~/.local/share/9drive/runtime and the model files first.')
    manifest = json.loads(output([PY, '-m', 'nine_drive_worker.builtins', 'manifest'], WORKER))
    taxonomy = output(BACKEND + ['-p', 'JSON.stringify(require("./dist/modules/ai/taxonomy/seed.js").DEFAULT_TAXONOMY_V1)'])
    subprocess.run([PY, '-m', 'nine_drive_worker.builtins', 'smoke'], cwd=WORKER, input=taxonomy, text=True, check=True)
    credentials = {}
    for row in manifest:
        key = secrets.token_urlsafe(32)
        credentials[row['grant']['task']] = key
        row['credentialHash'] = hashlib.sha256(key.encode()).hexdigest()
    payload = dict(enable=args.enable, workers=manifest)
    if args.owner:
        payload['owner'] = args.owner
    # Run an installed snapshot, never arbitrary edits in the working checkout.
    release = Path(tempfile.mkdtemp(dir=DATA, prefix='workers-'))
    for component in ['nine_drive_worker', 'examples/real_models']:
        shutil.copytree(WORKER / component, release / component,
                        ignore=shutil.ignore_patterns('__pycache__', 'models', 'fixture', 'tests', '.venv'))
    rows = json.loads(output(BACKEND + ['dist/modules/ai/provision.js'], data=json.dumps(payload)))
    for row in rows:
        row['secret'] = credentials[row['grant']['task']]
    write_workers(rows, release=release, face=False)
    write_workers(rows, release=release, face=True)
    subprocess.run(SYSTEM + ['daemon-reload'], check=True)
    subprocess.run(SYSTEM + ['enable', UNIT, FACE_UNIT], check=True)
    subprocess.run(SYSTEM + ['restart', UNIT, FACE_UNIT], check=True)
    print(f'Installed {len(rows)} workers. Check last_seen_at and systemctl --user status {UNIT} {FACE_UNIT}.')


if __name__ == '__main__':
    install()
