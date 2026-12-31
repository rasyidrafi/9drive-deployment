#!/usr/bin/env python3
"""Isolated end-to-end deploy.sh tests; no real Docker, HTTP, or credentials."""

import json
import os
from pathlib import Path
import re
import sys


SCRIPT = Path(__file__).with_name('deploy.sh')
DRAIN_SCRIPT = Path(__file__).with_name('check-drain.sh')
DRAIN_LABELS = [
    'processing_jobs', 'ai_jobs', 'media_jobs', 'compression_jobs', 'archive_jobs',
    'thumbnail_replica_queue', 'upload_sessions_busy', 'file_verifications',
    'compression_output_verifications', 'private_artifact_verifications',
]
NAME = 'fixture'
COORDINATORS = ['rendition-image-worker', 'rendition-video-worker', 'transfer-coordinator']
SERVICES = ['backend', *COORDINATORS, 'frontend']
IDS = {name.replace('-', '_'): str(i) * 64 for i, name in enumerate(['mysql', *SERVICES])}
OLD = dict(backend='sha256:' + 'a' * 64, frontend='sha256:' + 'b' * 64)
NEW = dict(backend='sha256:' + 'c' * 64, frontend='sha256:' + 'd' * 64)
for service in COORDINATORS:
    OLD[service.replace('-', '_')] = 'sha256:' + 'e' * 64
    NEW[service.replace('-', '_')] = 'sha256:' + 'f' * 64


def fake_command():
    cmd = Path(sys.argv[0]).name
    args = sys.argv[1:]

    directory = Path(sys.argv[0]).absolute().parent.parent
    db_file = directory / 'docker.json'
    db = json.loads(db_file.read_text())
    case = db['case']
    if cmd == 'docker':
        assert args[:2] == ['--host', 'unix:///var/run/docker.sock']
        assert os.environ.get('COMPOSE_REMOVE_ORPHANS') == 'false'
        assert 'MYSQL_PASSWORD' not in os.environ
        args = args[2:]
        if args[0] == 'compose':
            assert args[3:5] == ['--project-name', NAME], args
            assert args[5] == '--env-file'
            assert Path(args[6]).name == '.env'
            assert args[7] == '-f' and Path(args[8]).name == 'docker-compose.yml'
            opts = args[9:]
            override = Path(opts[1]) if opts[0] == '-f' else None
            if override:
                pairs = re.findall(r'^  ([a-z-]+):\n    image: (.+)$', override.read_text(), re.M)
                images = {service.replace('-', '_'): image for service, image in pairs}
                opts = opts[2:]
            if opts == ['config', '--quiet']:
                if case == 'invalid_config':
                    print('synthetic-invalid-config-secret', file=sys.stderr)
                    return 1
            elif opts == ['config', '--format', 'json']:
                print(json.dumps({'services': {'backend': {'environment': {'WORKER_MODE': db['mode']}}}}))
            elif opts[:2] == ['config', '--hash']:
                assert override.name == 'compare.yml'
                config_hash = 'f' if case == 'config_change' and opts[2] == 'backend' else 'a'
                print(opts[2], config_hash * 64)
            elif opts[:3] == ['ps', '--all', '--quiet']:
                print(db['containers'].get(opts[3].replace('-', '_'), ''))
            elif opts[0] == 'port':
                assert opts[1:] in (['backend', '4000'], ['frontend', '80'])
                print('127.0.0.1:' + ('4000' if opts[1] == 'backend' else '5173'))
            elif opts == ['build', 'backend', 'frontend', 'rendition-image-worker']:
                log(directory, 'build')
                assert override.name == 'candidate.yml'
                if case == 'build_failure':
                    return 1
                assert set(images) == set(NEW)
                assert len({images[name.replace('-', '_')] for name in COORDINATORS}) == 1
                for key, image in NEW.items():
                    if case in ('unchanged', 'config_change') or (case == 'frontend_only' and key != 'frontend'):
                        image = db['images'][key]
                    db['tags'][images[key]] = image
            elif opts[0] == 'up':
                assert len(opts) == 8, opts
                assert opts[1:7] == ['--detach', '--no-deps', '--force-recreate', '--no-build', '--pull', 'never']
                service = opts[-1]
                key = service.replace('-', '_')
                assert key in IDS
                release = 'rollback' if override.name == 'rollback.yml' else 'candidate'
                log(directory, f'up {release} {service}')
                if service == 'backend':
                    db['running_mode'] = (db['old_mode'] if release == 'rollback' else db['mode'])
                if release == 'rollback' and service in COORDINATORS:
                    assert f'old-{service}' in override.read_text()
                if release == 'rollback' and service == 'backend' and case == 'rollback_failure':
                    return 1
                if release == 'rollback' and service == 'transfer-coordinator' and case == 'transfer_rollback_failure':
                    return 1
                db['images'][key] = db['tags'][images[key]]
                db['containers'][key] = IDS[key]
                db_file.write_text(json.dumps(db))
                if release == 'candidate' and case == f'{service}_failure' and service in COORDINATORS:
                    return 1
                if release == 'candidate' and service == 'frontend' and case in ('partial_up_failure', 'transfer_rollback_failure'):
                    return 1
            else:
                raise AssertionError(opts)
        elif args[:3] == ['ps', '--all', '--quiet']:
            assert args[3:6] == ['--filter', 'label=com.docker.compose.project=fixture', '--filter']
            assert args[6].startswith('label=com.docker.compose.service=')
            if case == 'inspect_error':
                return 1
            if case == 'orphan' and args[6].endswith('compression-worker'):
                print('9' * 64)
        elif args[:3] == ['image', 'inspect', '--format'] and 'io.9drive.control-plane' in args[3]:
            if ((case == 'old_relay' and args[-1] in OLD.values()) or
                    (case == 'candidate_relay' and args[-1] in NEW.values())):
                print('<no value>')
            else:
                print('direct-s3-v1')
        elif args[0] == 'cp':
            assert len(args) == 3 and args[1].endswith(':/coordinator/server.crt'), args
            assert args[1].startswith(IDS['transfer_coordinator'] + ':')
            Path(args[2]).write_text('fixture-transfer-cert')
        elif args[:3] == ['inspect', '--type', 'container']:
            service = next(k for k, v in db['containers'].items() if v == args[-1])
            if args[-2] == '{{json .Config.Env}}':
                print(json.dumps(['WORKER_MODE=' + db['running_mode']]))
            elif '.Config.Healthcheck.Test' in args[-2]:
                print(json.dumps(['CMD-SHELL', 'old-healthcheck /ready']))
            elif args[-2] == '{{json .Config.Entrypoint}}{{println}}{{json .Config.Cmd}}':
                print(json.dumps(['/bin/sh', '-c']))
                command = 'old-' + service.replace('_', '-')
                print(json.dumps([command]))
            elif 'config-hash' in args[-2]:
                print('9drive-release/fixture-' + service + ':last', 'a' * 64)
            elif '.State.Pid' in args[-2]:
                assert '.State.Health' in args[-2]
                key = service.replace('-', '_')
                if case == 'coordinator_process_failure' and service == 'rendition_image_worker' and db['images'][key] == NEW[key]:
                    print('stopped')
                elif case == 'coordinator_unhealthy' and service == 'transfer_coordinator' and db['images'][key] == NEW[key]:
                    print('1234 unhealthy')
                else:
                    print('1234 none')
            elif service == 'mysql':
                assert '.State.Health.Status' in args[-2]
                print(db['mysql_health'])
            else:
                assert '.Image' in args[-2]
                print(db['images'].get(service, ''))
        elif args[:2] == ['image', 'tag']:
            assert args[2] in OLD.values()
            assert args[3].startswith('9drive-release-rollback/')
            log(directory, 'tag ' + args[2])
            db['tags'][args[3]] = args[2]
        elif args[:4] == ['image', 'inspect', '--format', '{{.Id}}']:
            print(db['tags'].get(args[-1], ''))
        else:
            raise AssertionError(args)
        db_file.write_text(json.dumps(db))
    elif cmd == 'curl':
        output = Path(args[args.index('--output') + 1])
        url = args[-1]
        if url.startswith('https://127.0.0.1:9417/'):
            assert url == 'https://127.0.0.1:9417/verification/renew'
            assert args[args.index('--proto') + 1] == '=https'
            assert args[args.index('--noproxy') + 1] == '*'
            assert '--header' not in args and '--data' not in args
            cert = Path(args[args.index('--cacert') + 1])
            assert cert.read_text() == 'fixture-transfer-cert'
            phase = 'new' if db['images']['transfer_coordinator'] == NEW['transfer_coordinator'] else 'old'
            log(directory, f'transfer-probe {phase}')
            status, body = '401', '{"code":"PROCESSING_AUTH","message":"Processing worker authentication failed."}'
            if case == 'transfer_probe_failure' and phase == 'new':
                status, body = '503', '{"status":"error"}'
            elif case == 'transfer_probe_auth_failure' and phase == 'new':
                body = '{"code":"OTHER","message":"Unexpected."}'
            elif case == 'old_transfer_probe_failure' and phase == 'old':
                status, body = '503', '{"status":"error"}'
            elif case == 'transfer_rollback_probe_failure' and phase == 'old':
                events = directory / 'events'
                if events.exists() and 'up candidate' in events.read_text():
                    status, body = '503', '{"status":"error"}'
        else:
            assert url.startswith('http://127.0.0.1:'), url
            status, body = '200', '<div id="root"></div>'
            if url.endswith(':4000/ready'):
                phase = 'new' if db['images']['backend'] == NEW['backend'] else 'old'
                log(directory, f'ready {phase}')
                if phase == 'old' and case == 'missing_ready':
                    status = '404'
                if phase == 'new' and case in ('ready_failure', 'rollback_failure'):
                    status = '503'
            elif url.endswith(':5173/api/ready'):
                body = '{"status":"ok"}'
                if case == 'proxy_failure' and db['images']['frontend'] == NEW['frontend']:
                    body = '<div id="root"></div>'  # misleading 200 SPA fallback
            elif url.endswith(':5173/'):
                phase = 'new' if db['images']['frontend'] == NEW['frontend'] else 'old'
                log(directory, f'frontend {phase}')
                if phase == 'new' and case in ('frontend_failure', 'transfer_rollback_probe_failure'):
                    body = 'not the 9Drive app'
            else:
                raise AssertionError(url)
        output.write_text(body)
        print(status, end='')
    else:
        raise AssertionError(cmd)
    return 0


def log(directory, message):
    with (directory / 'events').open('a') as output:
        print(message, file=output)


# Each simulated CLI invocation starts a new process. Avoid importing the test
# runner and fixture machinery hundreds of times during one release check.
if __name__ == '__main__' and Path(sys.argv[0]).name in ('docker', 'curl'):
    sys.exit(fake_command())

import fcntl
import shutil
import subprocess
import tempfile
import unittest


class DeployTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory(prefix='9drive-release-test-')
        self.addCleanup(fixture.cleanup)
        self.base = Path(fixture.name)
        self.deploy = self.base / 'checkout'
        self.app = self.base / 'app-origin'
        for repo in (self.deploy, self.app):
            repo.mkdir()
            self.git(repo, 'init', '-q')
        (self.app / 'tracked').touch()
        (self.app / '.gitignore').write_text('.env\n')
        self.git(self.app, 'add', '.')
        self.git(self.app, 'commit', '-qm', 'app fixture')
        self.git(self.deploy, '-c', 'protocol.file.allow=always', 'submodule', 'add', '-q', str(self.app), '9drive')
        (self.deploy / 'docker-compose.yml').write_text('services: {}\n')
        (self.deploy / 'ops/release').mkdir(parents=True)
        shutil.copy2(SCRIPT, self.deploy / 'ops/release/deploy.sh')
        self.git(self.deploy, 'add', '.')
        self.git(self.deploy, 'commit', '-qm', 'release fixture')
        self.sha = self.git(self.deploy, 'rev-parse', 'HEAD').strip()

        self.state = self.base / 'state'
        self.state.mkdir(mode=0o700)
        self.env_file = self.base / '.env'
        self.env_file.write_text('MYSQL_PASSWORD=fixture-not-a-secret\n')
        self.env_file.chmod(0o600)
        bin_dir = self.base / 'bin'
        bin_dir.mkdir()
        (bin_dir / 'sleep').symlink_to('/bin/true')
        for command in ('docker', 'curl'):
            tool = bin_dir / command
            shutil.copyfile(__file__, tool)
            tool.chmod(0o700)
        self.env = dict(os.environ, PATH=f'{bin_dir}:{os.environ["PATH"]}', RUNNER_WORKSPACE=str(self.deploy),
                        MYSQL_PASSWORD='must-not-be-in-docker-environment', COMPOSE_REMOVE_ORPHANS='true')

    @staticmethod
    def git(repo, *args):
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
        return subprocess.check_output(['git', '-C', str(repo), '-c', 'user.name=Release',
                                        '-c', 'user.email=fixture@example.invalid', *args], env=env, text=True)

    def configure(self, case, mysql_health='healthy', mode='external-only', old_mode='external-only'):
        containers = dict(IDS)
        images = dict(OLD)
        if case == 'missing_coordinator':
            containers.pop('transfer_coordinator')
        (self.base / 'docker.json').write_text(json.dumps(dict(
            case=case, containers=containers, mysql_health=mysql_health, images=images, tags={}, mode=mode, old_mode=old_mode, running_mode=old_mode)))

    def invoke(self, *, sha=None, env_file=None, external=True):
        args = [str(self.deploy / 'ops/release/deploy.sh'), '--project', NAME, '--state-dir', str(self.state),
                '--env-file', str(env_file or self.env_file), '--expected-sha', sha or self.sha]
        if external:
            args.append('--external-env')
        return subprocess.run(args, cwd=self.base, env=self.env, capture_output=True, text=True, timeout=30)

    def check_images(self, expected):
        db = json.loads((self.base / 'docker.json').read_text())
        self.assertEqual(db['images'], expected)
        self.assertEqual(db['containers']['mysql'], IDS['mysql'])

    def events(self):
        path = self.base / 'events'
        return path.read_text().splitlines() if path.exists() else []

    def ups(self):
        return [event for event in self.events() if event.startswith('up ')]

    def test_success_gates_frontend_after_backend_readiness(self):
        self.configure('success')
        run = self.invoke()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.check_images(NEW)
        self.assertEqual(self.ups(), ['up candidate ' + service for service in SERVICES])
        self.assertLess(self.events().index('ready new'), self.events().index('up candidate rendition-image-worker'))
        self.assertEqual(self.events().count('transfer-probe old'), 1)
        self.assertEqual(self.events().count('transfer-probe new'), 2)
        self.assertFalse((self.state / f'{NAME}.pending').exists())

    def test_coordinator_process_failure_rolls_back_touched_services(self):
        self.configure('coordinator_process_failure')
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('rendition-image-worker did not pass readiness checks', run.stderr)
        self.assertEqual(self.ups(), [f'up {phase} {name}' for phase in ('candidate', 'rollback') for name in SERVICES[:2]])
        self.check_images(OLD)

    def test_transfer_unhealthy_healthcheck_fails_readiness(self):
        self.configure('coordinator_unhealthy')
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('transfer-coordinator did not pass readiness checks', run.stderr)
        self.check_images(OLD)

    def test_transfer_ready_auth_contract_failure_rolls_back(self):
        for case in ('transfer_probe_failure', 'transfer_probe_auth_failure'):
            with self.subTest(case=case):
                self.configure(case)
                start = len(self.ups())
                run = self.invoke()
                self.assertNotEqual(run.returncode, 0)
                self.assertIn('transfer-coordinator did not pass readiness checks', run.stderr)
                self.assertEqual(self.ups()[start:], [f'up {phase} {name}' for phase in ('candidate', 'rollback') for name in SERVICES[:4]])
                self.check_images(OLD)

    def test_existing_transfer_must_pass_readiness_before_build(self):
        self.configure('old_transfer_probe_failure')
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('existing transfer-coordinator did not pass readiness checks', run.stderr)
        self.assertNotIn('build', self.events())
        self.assertEqual(self.ups(), [])

    def test_rollback_fails_when_restored_transfer_is_not_ready(self):
        self.configure('transfer_rollback_probe_failure')
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('rollback incomplete or unhealthy', run.stderr)
        pending = self.state / f'{NAME}.pending'
        self.assertIn('transfer-coordinator:', (pending / 'rollback.yml').read_text())
        self.assertIn('transfer-probe old', self.events())
        self.assertIn('up rollback transfer-coordinator', self.events())

    def test_cached_release_still_probes_without_restarting(self):
        self.configure('unchanged')
        run = self.invoke()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.ups(), [])
        self.assertEqual(self.events().count('ready old'), 3)

    def test_frontend_only_build_leaves_api_and_workers_running(self):
        self.configure('frontend_only')
        run = self.invoke()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.ups(), ['up candidate frontend'])

    def test_runtime_change_replaces_backend_and_refreshes_nginx_dns(self):
        self.configure('config_change')
        run = self.invoke()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(self.ups(), ['up candidate backend', 'up candidate frontend'])

    def test_build_failure_leaves_live_containers_unchanged(self):
        self.configure('build_failure')
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('app image build failed', run.stderr)
        self.check_images(OLD)
        self.assertEqual(self.ups(), [])

    def test_backend_readiness_failure_rolls_back_before_other_services(self):
        self.configure('ready_failure')
        run = self.invoke()
        self.assertIn('backend /ready did not return HTTP 200', run.stderr)
        self.assertEqual(self.ups(), ['up candidate backend', 'up rollback backend'])
        self.check_images(OLD)

    def test_frontend_failure_restores_every_control_service(self):
        self.configure('frontend_failure')
        self.assertIn('frontend smoke failed', self.invoke().stderr)
        self.assertEqual(self.ups(), [f'up {phase} {name}' for phase in ('candidate', 'rollback') for name in SERVICES])
        self.check_images(OLD)

    def test_proxy_must_serve_readiness_not_spa_fallback(self):
        self.configure('proxy_failure')
        self.assertIn('final app image or readiness checks failed', self.invoke().stderr)
        self.check_images(OLD)

    def test_failed_recreate_may_need_rollback_even_if_it_exits_nonzero(self):
        self.configure('partial_up_failure')
        self.assertIn('frontend recreate failed', self.invoke().stderr)
        self.check_images(OLD)

    def test_coordinator_failures_restore_touched_services(self):
        for name in COORDINATORS:
            with self.subTest(name=name):
                self.configure(name + '_failure')
                start = len(self.ups())
                self.assertIn(name + ' recreate failed', self.invoke().stderr)
                touched = SERVICES[:SERVICES.index(name) + 1]
                self.assertEqual(self.ups()[start:], [f'up {phase} {svc}' for phase in ('candidate', 'rollback') for svc in touched])
                self.check_images(OLD)

    def test_transfer_rollback_failure_preserves_journal(self):
        self.configure('transfer_rollback_failure')
        self.assertIn('rollback incomplete or unhealthy', self.invoke().stderr)
        pending = self.state / f'{NAME}.pending'
        self.assertIn('transfer-coordinator:', (pending / 'rollback.yml').read_text())
        self.assertIn('transfer-coordinator=' + OLD['transfer_coordinator'], (pending / 'baseline').read_text())

    def test_failed_rollback_blocks_another_release(self):
        self.configure('rollback_failure')
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('rollback incomplete or unhealthy', run.stderr)
        pending = self.state / f'{NAME}.pending'
        self.assertTrue((pending / 'rollback.yml').is_file())
        self.assertTrue((pending / 'baseline').is_file())
        events = self.events()
        retry = self.invoke()
        self.assertIn('requires operator recovery', retry.stderr)
        self.assertEqual(self.events(), events)

    def test_hosts_lock_covers_checkout_and_docker_operations(self):
        with (self.state / f'{NAME}.lock').open('w') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run = self.invoke()
        self.assertIn('another release already holds', run.stderr)
        self.assertEqual(self.events(), [])

    def test_refuses_wrong_release_or_dirty_app_context(self):
        self.assertIn('not the requested deployment commit', self.invoke(sha='a' * 40).stderr)
        (self.deploy / '9drive' / '.env').write_text('synthetic-untracked-file\n')
        self.assertIn('9drive must be pristine', self.invoke().stderr)
        self.assertEqual(self.events(), [])

    def test_refuses_initialized_submodule_at_wrong_commit(self):
        self.git(self.deploy / '9drive', 'commit', '--allow-empty', '-qm', 'not the pinned gitlink')
        self.assertIn('does not match the pinned gitlink', self.invoke().stderr)
        self.assertEqual(self.events(), [])

    def test_private_external_env_policy(self):
        self.env_file.chmod(0o644)
        self.assertIn('env file must have mode', self.invoke().stderr)
        inside = self.deploy / '.env'
        inside.touch(mode=0o600)
        self.assertIn('runner env file must be outside', self.invoke(env_file=inside).stderr)

    def test_unhealthy_mysql_fails_before_build(self):
        self.configure('success', mysql_health='unhealthy')
        self.assertIn('one healthy MySQL container', self.invoke().stderr)
        self.assertEqual(self.events(), [])

    def test_compose_config_errors_do_not_print_env_content(self):
        self.configure('invalid_config')
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('root Compose config validation failed', run.stderr)
        self.assertNotIn('synthetic-invalid-config-secret', run.stderr + run.stdout)

    def test_refuses_incompatible_releases_without_recreating_services(self):
        for case, reason in [
            ('old_relay', 'existing stack lacks direct S3 release labels'),
            ('candidate_relay', 'candidate is missing direct S3 release labels'),
            ('missing_ready', 'existing backend is not ready'),
            ('missing_coordinator', 'all direct coordinators must already be running'),
            ('orphan', 'local executor containers exist'),
            ('inspect_error', 'cannot be inspected'),
        ]:
            with self.subTest(case=case):
                self.configure(case)
                self.assertIn(reason, self.invoke().stderr)
                self.assertEqual(self.ups(), [])

    def test_invalid_modes_fail_before_build(self):
        self.configure('success', mode='bad')
        self.assertIn('requires external-only', self.invoke().stderr)
        self.configure('success', old_mode='hybrid')
        self.assertIn('previous backend is not external-only', self.invoke().stderr)
        self.assertNotIn('build', self.events())


class CheckDrainTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory(prefix='9drive-drain-test-')
        self.addCleanup(fixture.cleanup)
        self.base = Path(fixture.name)
        self.bin = self.base / 'bin'
        self.bin.mkdir()
        self.query = self.base / 'query.sql'
        self.rows = self.base / 'rows.tsv'
        self.fail = self.base / 'fail'
        ssh = self.bin / 'ssh'
        ssh.write_text(
            '#!/bin/sh\n'
            'cat > "$CHECK_DRAIN_QUERY"\n'
            'if [ -f "$CHECK_DRAIN_FAIL" ]; then echo synthetic-failure >&2; exit 255; fi\n'
            'cat "$CHECK_DRAIN_ROWS"\n'
        )
        ssh.chmod(0o700)
        self.env = dict(os.environ, PATH=f'{self.bin}:{os.environ["PATH"]}',
                        CHECK_DRAIN_QUERY=str(self.query), CHECK_DRAIN_ROWS=str(self.rows),
                        CHECK_DRAIN_FAIL=str(self.fail))

    def configure(self, counts=None):
        counts = counts or {}
        self.rows.write_text('\n'.join(f'{label}\t{counts.get(label, 0)}' for label in DRAIN_LABELS))

    def invoke(self, *args):
        return subprocess.run(['bash', str(DRAIN_SCRIPT), *args], env=self.env,
                              capture_output=True, text=True, timeout=10)

    def test_zero_leases_queries_real_in_flight_work_and_tolerates_older_schemas(self):
        self.configure()
        run = self.invoke()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn('check-drain: drained (0 active leases)', run.stdout)
        for label in DRAIN_LABELS:
            self.assertIn(f'active-leases {label}=0', run.stdout)
        query = self.query.read_text()
        upload_select = next(line for line in query.splitlines() if 'SELECT "upload_sessions_busy"' in line)
        self.assertIn('status = "s3_busy"', upload_select)
        self.assertIn('s3_updated_at > UTC_TIMESTAMP(3) - INTERVAL 900 SECOND', upload_select)
        self.assertNotIn('s3_multipart', upload_select)
        self.assertNotIn('FROM upload_sessions WHERE status = "active"', query)
        self.assertIn('verify_after > UTC_TIMESTAMP(3)', query)
        self.assertIn('outputVerifyAfter > UTC_TIMESTAMP(3)', query)
        self.assertIn('private_artifact_verifications', query)
        self.assertGreaterEqual(query.count('information_schema.columns'), len(DRAIN_LABELS))
        self.assertGreaterEqual(query.count('PREPARE check_drain FROM @sql'), len(DRAIN_LABELS))
        self.assertGreaterEqual(query.count('DEALLOCATE PREPARE check_drain'), len(DRAIN_LABELS))
        for label in ('thumbnail_replica_queue', 'upload_sessions_busy', 'compression_output_verifications', 'private_artifact_verifications'):
            self.assertIn(f"'SELECT \"{label}\", 0'", query)

    def test_any_in_flight_lease_blocks_deploy(self):
        for label in ('upload_sessions_busy', 'file_verifications',
                      'compression_output_verifications', 'private_artifact_verifications'):
            with self.subTest(label=label):
                self.configure({label: 1})
                run = self.invoke()
                self.assertEqual(run.returncode, 1, run.stderr)
                self.assertIn(f'active-leases {label}=1', run.stdout)
                self.assertIn('check-drain: NOT drained (1 active leases)', run.stderr)

    def test_invalid_or_incomplete_results_fail_closed(self):
        self.configure()
        valid = self.rows.read_text()
        cases = [
            ('\n'.join(valid.splitlines()[:-1]), 'incomplete lease results'),
            (valid.replace('\t0', '\tunknown', 1), 'invalid lease results'),
            (valid.replace('\t0', '\t0\textra', 1), 'invalid lease results'),
            (valid.replace('processing_jobs', 'wrong_table', 1), 'invalid lease results'),
        ]
        for content, reason in cases:
            with self.subTest(reason=reason):
                self.rows.write_text(content)
                run = self.invoke()
                self.assertEqual(run.returncode, 2)
                self.assertIn(f'check-drain: {reason}', run.stderr)

    def test_database_read_failure_and_bad_usage_exit_2(self):
        self.configure()
        self.fail.touch()
        run = self.invoke()
        self.assertEqual(run.returncode, 2)
        self.assertIn('cannot read Bull database', run.stderr)
        self.fail.unlink()
        run = self.invoke('bad')
        self.assertEqual(run.returncode, 2)
        self.assertIn('usage: check-drain.sh [bull|ono]', run.stderr)
        run = self.invoke('bull', 'extra')
        self.assertEqual(run.returncode, 2)
        self.assertIn('usage: check-drain.sh [bull|ono]', run.stderr)

    def test_release_scripts_pass_bash_syntax_check(self):
        for script in (SCRIPT, DRAIN_SCRIPT):
            with self.subTest(script=script.name):
                run = subprocess.run(['bash', '-n', str(script)], capture_output=True, text=True, timeout=10)
                self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == '__main__':
    unittest.main()
