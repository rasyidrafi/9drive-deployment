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
SYSTEM = ['systemctl', '--user']
BACKEND = ['docker', 'compose', 'exec', '-T', 'backend', 'node']


def output(cmd, cwd=ROOT, data=None):
    return subprocess.check_output(cmd, cwd=cwd, input=data, text=True)


def grant_key(grant):
    return grant['task'], grant['modelId'], grant['modelRevision']


def profile_id(grant):
    encoded = json.dumps(grant_key(grant), separators=(',', ':')).encode()
    return hashlib.sha256(encoded).hexdigest()


def prepare_credentials(manifest):
    credentials = {}
    for row in manifest:
        key = grant_key(row['grant'])
        if key in credentials:
            raise SystemExit('Duplicate grant in the built-in worker manifest.')
        secret = secrets.token_urlsafe(32)
        credentials[key] = secret
        row['credentialHash'] = hashlib.sha256(secret.encode()).hexdigest()
    return credentials


def bind_credentials(rows, credentials):
    keys = [grant_key(row['grant']) for row in rows]
    if sorted(keys) != sorted(credentials) or len({row['workerId'] for row in rows}) != len(rows):
        raise SystemExit('Provisioning did not return one worker per grant.')
    return [{**row, 'secret': credentials[key]} for row, key in zip(rows, keys)]


def worker_groups(rows):
    shared = []
    for row in rows:
        if row['grant']['task'] == 'face.analysis':
            instance = f'9drive-face-{profile_id(row["grant"])}'
            yield f'{instance}.service', f'{instance}-credentials.json', [row], True
        else:
            shared.append(row)
    if shared:
        yield UNIT, 'credentials.json', shared, False


def write_worker_group(rows, *, release, unit_name, filename, face):
    with tempfile.NamedTemporaryFile(mode='w', dir=DATA, delete=False) as file:
        json.dump(rows, file)
    os.replace(file.name, DATA / filename)
    service = Path.home() / '.config/systemd/user' / unit_name
    service.parent.mkdir(exist_ok=True, parents=True)
    unit = (ROOT / 'ops/builtins/worker.service').read_text()
    values = {'RELEASE': release.name, 'CREDENTIALS': filename, 'CPU': '200%' if face else '600%',
              'MEMORY': '2G' if face else '10G', 'THREADS': '1' if face else '2'}
    for key, value in values.items():
        unit = unit.replace(f'@{key}@', value)
    service.write_text(unit)
    return service


def snapshot_worker(release):
    for component in ['nine_drive_worker', 'examples/real_models']:
        shutil.copytree(WORKER / component, release / component,
                        ignore=shutil.ignore_patterns('__pycache__', 'models', 'fixture', 'tests', '.venv'))
    manifest = Path('contracts/ai/profiles.json')
    (release / manifest.parent).mkdir(parents=True)
    source = WORKER.parent / manifest
    additional = json.loads(os.environ.get('AI_PROFILES', '[]'))
    if additional:
        (release / manifest).write_text(json.dumps(json.loads(source.read_text()) + additional))
    else:
        shutil.copyfile(source, release / manifest)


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
    credentials = prepare_credentials(manifest)
    payload = dict(enable=args.enable, workers=manifest)
    if args.owner:
        payload['owner'] = args.owner
    # Run an installed snapshot, never arbitrary edits in the working checkout.
    release = Path(tempfile.mkdtemp(dir=DATA, prefix='workers-'))
    snapshot_worker(release)
    rows = json.loads(output(BACKEND + ['dist/modules/ai/provision.js'], data=json.dumps(payload)))
    rows = bind_credentials(rows, credentials)
    units = []
    for unit_name, filename, group, face in worker_groups(rows):
        units.append(write_worker_group(group, release=release, unit_name=unit_name, filename=filename, face=face).name)
    subprocess.run(SYSTEM + ['daemon-reload'], check=True)
    subprocess.run(SYSTEM + ['enable', *units], check=True)
    subprocess.run(SYSTEM + ['restart', *units], check=True)
    print(f'Installed {len(rows)} workers. Check last_seen_at and systemctl --user status {" ".join(units)}.')


if __name__ == '__main__':
    install()
