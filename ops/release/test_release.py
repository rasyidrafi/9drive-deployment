#!/usr/bin/env python3
"""Isolated end-to-end deploy.sh tests; no real Docker, HTTP, or credentials."""

import json
import os
from pathlib import Path
import re
import sys


SCRIPT = Path(__file__).with_name('deploy.sh')
NAME = 'fixture'
IDS = dict(mysql='0' * 64, backend='1' * 64, frontend='2' * 64, media_worker='3' * 64,
            compression_worker='4' * 64, processing_worker='5' * 64, rendition_image_worker='6' * 64, rendition_video_worker='7' * 64)
OLD = dict(backend='sha256:' + 'a' * 64, frontend='sha256:' + 'b' * 64,
           media_worker='sha256:' + 'e' * 64, compression_worker='sha256:' + '9' * 64, processing_worker='sha256:' + '8' * 64)
NEW = dict(backend='sha256:' + 'c' * 64, frontend='sha256:' + 'd' * 64,
           media_worker='sha256:' + 'f' * 64, compression_worker='sha256:' + 'f' * 64, processing_worker='sha256:' + '7' * 64)
OLD.update(rendition_image_worker=OLD['media_worker'], rendition_video_worker=OLD['media_worker'])
NEW.update(rendition_image_worker=NEW['media_worker'], rendition_video_worker=NEW['media_worker'])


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
            elif opts[:4] == ['build', 'backend', 'frontend', 'media-worker']:
                assert opts[4:] == ([] if db['mode'] == 'external-only' else ['processing-worker'])
                log(directory, 'build')
                assert override.name == 'candidate.yml'
                if case == 'build_failure':
                    return 1
                assert images['media_worker'] == images['compression_worker']
                for key, image in NEW.items():
                    if key == 'processing_worker' and db['mode'] == 'external-only':
                        continue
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
                    if release == 'rollback':
                        assert f"WORKER_MODE: {db['old_mode']}" in override.read_text()
                if release == 'rollback' and service == 'backend' and case == 'legacy_ready_failure':
                    assert '/health' in override.read_text()
                if release == 'rollback' and service == 'processing-worker':
                    assert 'old-processing-worker $$WORKER_TASKS' in override.read_text()
                if release == 'rollback' and service.startswith('rendition-'):
                    assert f'old-{service}' in override.read_text()
                if release == 'rollback' and service == 'backend' and case == 'rollback_failure':
                    return 1
                if release == 'rollback' and service == 'media-worker' and case == 'worker_rollback_failure':
                    return 1
                if release == 'rollback' and service == 'compression-worker' and case == 'compression_worker_rollback_failure':
                    return 1
                db['images'][key] = db['tags'][images[key]]
                db['containers'][key] = IDS[key]
                db_file.write_text(json.dumps(db))
                if release == 'candidate' and service == 'media-worker' and case == 'worker_failure':
                    return 1
                if release == 'candidate' and service == 'compression-worker' and case == 'compression_worker_failure':
                    return 1
                if release == 'candidate' and service == 'processing-worker' and case == 'processing_worker_failure':
                    return 1
                if release == 'candidate' and service == 'frontend' and case in (
                    'partial_up_failure', 'worker_rollback_failure', 'compression_worker_rollback_failure'
                ):
                    return 1  # simulates a daemon failure after replacing a container
            elif opts[0] == 'rm':
                assert opts[:3] == ['rm', '--stop', '--force'] and opts[3] in ('media-worker', 'compression-worker', 'processing-worker', 'rendition-image-worker', 'rendition-video-worker'), opts
                service = opts[3]
                key = service.replace('-', '_')
                log(directory, f'rm {service}')
                db['containers'].pop(key, None)
                db['images'].pop(key, None)
                db_file.write_text(json.dumps(db))
            else:
                raise AssertionError(opts)
        elif args[:3] == ['inspect', '--type', 'container']:
            service = next(k for k, v in db['containers'].items() if v == args[-1])
            if args[-2] == '{{json .Config.Env}}':
                print(json.dumps(['WORKER_MODE=' + db['running_mode']]))
            elif '.Config.Healthcheck.Test' in args[-2]:
                print(json.dumps(['CMD-SHELL', 'old-healthcheck /health' if case == 'legacy_ready_failure' else 'old-healthcheck /ready']))
            elif args[-2] == '{{json .Config.Entrypoint}}{{println}}{{json .Config.Cmd}}':
                print(json.dumps(['/bin/sh', '-c']))
                command = 'old-' + service.replace('_', '-')
                print(json.dumps([command + (' $WORKER_TASKS' if service == 'processing_worker' else '')]))
            elif 'config-hash' in args[-2]:
                print('9drive-release/fixture-' + service + ':last', 'a' * 64)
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
        assert url.startswith('http://127.0.0.1:')
        status, body = '200', '<div id="root"></div>'
        if url.endswith(':4000/ready'):
            phase = 'new' if db['images']['backend'] == NEW['backend'] else 'old'
            log(directory, f'ready {phase}')
            if phase == 'old' and case == 'legacy_ready_failure':
                status = '404'
            if phase == 'new' and case in ('legacy_ready_failure', 'rollback_failure'):
                status = '503'
        elif url.endswith(':4000/health'):
            log(directory, 'health old')
            assert db['images']['backend'] == OLD['backend']
        elif url.endswith((':5173/api/ready', ':5173/api/health')):
            body = '{"status":"ok"}'
            if case == 'proxy_failure' and db['images']['frontend'] == NEW['frontend']:
                body = '<div id="root"></div>'  # misleading 200 SPA fallback
        elif url.endswith(':5173/'):
            phase = 'new' if db['images']['frontend'] == NEW['frontend'] else 'old'
            log(directory, f'frontend {phase}')
            if phase == 'new' and case == 'frontend_failure':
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

    def configure(self, case, mysql_health='healthy', with_worker=True, with_compression_worker=True, with_processing_worker=True, mode='hybrid', old_mode='hybrid'):
        containers = dict(IDS)
        images = dict(OLD)
        if case in ('unchanged', 'config_change', 'frontend_only'):
            images['compression_worker'] = images['media_worker']
        if not with_worker:
            containers.pop('media_worker', None)
            images.pop('media_worker', None)
        if not with_compression_worker:
            containers.pop('compression_worker', None)
            images.pop('compression_worker', None)
        if not with_processing_worker:
            containers.pop('processing_worker', None)
            images.pop('processing_worker', None)
        (self.base / 'docker.json').write_text(json.dumps(dict(
            case=case, containers=containers, mysql_health=mysql_health, images=images, tags={}, mode=mode, old_mode=old_mode, running_mode=old_mode)))

    def invoke(self, *, sha=None, env_file=None, external=True, confirm=False):
        args = [str(self.deploy / 'ops/release/deploy.sh'), '--project', NAME, '--state-dir', str(self.state),
                '--env-file', str(env_file or self.env_file), '--expected-sha', sha or self.sha]
        if external:
            args.append('--external-env')
        if confirm:
            args.append('--confirm-external-ready')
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
        self.assertEqual(self.events(), ['ready old', 'frontend old', 'tag ' + OLD['backend'], 'tag ' + OLD['frontend'],
                                        'tag ' + OLD['media_worker'], 'tag ' + OLD['compression_worker'], 'tag ' + OLD['processing_worker'],
                                        'tag ' + OLD['rendition_image_worker'], 'tag ' + OLD['rendition_video_worker'],
                                        'build', 'up candidate backend', 'ready new',
                                        'up candidate media-worker', 'up candidate compression-worker',
                                        'up candidate processing-worker', 'up candidate rendition-image-worker', 'up candidate rendition-video-worker', 'up candidate frontend', 'frontend new', 'ready new'])
        self.assertEqual(list(self.state.iterdir()), [self.state / f'{NAME}.lock'])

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

    def test_new_backend_must_pass_ready_even_if_original_is_legacy(self):
        self.configure('legacy_ready_failure')
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('original app images restored', run.stderr)
        self.assertEqual(self.ups(), ['up candidate backend', 'up rollback backend'])
        self.assertEqual(self.events().count('health old'), 2)
        self.check_images(OLD)

    def test_frontend_wrong_html_rolls_back_both_images(self):
        self.configure('frontend_failure')
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('frontend smoke failed', run.stderr)
        self.assertEqual(self.ups(), ['up candidate backend', 'up candidate media-worker',
                                      'up candidate compression-worker', 'up candidate processing-worker', 'up candidate rendition-image-worker', 'up candidate rendition-video-worker', 'up candidate frontend',
                                      'up rollback backend', 'up rollback media-worker',
                                      'up rollback compression-worker', 'up rollback processing-worker', 'up rollback rendition-image-worker', 'up rollback rendition-video-worker', 'up rollback frontend'])
        self.check_images(OLD)

    def test_proxy_must_serve_readiness_not_spa_fallback(self):
        self.configure('proxy_failure')
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('original app images restored', run.stderr)
        self.check_images(OLD)

    def test_failed_recreate_may_need_rollback_even_if_it_exits_nonzero(self):
        self.configure('partial_up_failure')
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('frontend recreate failed', run.stderr)
        self.assertIn('original app images restored', run.stderr)
        self.check_images(OLD)

    def test_worker_failure_rolls_back_backend_and_worker(self):
        self.configure('worker_failure')
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('media-worker recreate failed', run.stderr)
        self.assertIn('original app images restored', run.stderr)
        self.assertEqual(self.ups(), ['up candidate backend', 'up candidate media-worker',
                                      'up rollback backend', 'up rollback media-worker'])
        self.check_images(OLD)

    def test_legacy_stack_without_worker_builds_and_removes_worker_on_rollback(self):
        self.configure('worker_failure', with_worker=False)
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('media-worker recreate failed', run.stderr)
        self.assertIn('original app images restored', run.stderr)
        self.assertEqual(self.ups(), ['up candidate backend', 'up candidate media-worker',
                                      'up rollback backend'])
        self.assertIn('rm media-worker', self.events())
        self.check_images({key: value for key, value in OLD.items() if key != 'media_worker'})

    def test_success_upgrades_stack_without_compression_worker(self):
        self.configure('success', with_compression_worker=False)
        run = self.invoke()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.check_images(NEW)
        self.assertEqual(self.ups(), ['up candidate backend', 'up candidate media-worker',
                                      'up candidate compression-worker', 'up candidate processing-worker', 'up candidate rendition-image-worker', 'up candidate rendition-video-worker', 'up candidate frontend'])
        self.assertIn('tag ' + OLD['media_worker'], self.events())
        self.assertNotIn('tag ' + OLD['compression_worker'], self.events())

    def test_compression_worker_failure_rolls_back_backend_and_both_workers(self):
        self.configure('compression_worker_failure')
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('compression-worker recreate failed', run.stderr)
        self.assertIn('original app images restored', run.stderr)
        self.assertEqual(self.ups(), ['up candidate backend', 'up candidate media-worker',
                                      'up candidate compression-worker', 'up rollback backend',
                                      'up rollback media-worker', 'up rollback compression-worker'])
        self.check_images(OLD)

    def test_new_processing_worker_is_removed_on_failed_rollout(self):
        self.configure('processing_worker_failure', with_processing_worker=False)
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('processing-worker recreate failed', run.stderr)
        self.assertIn('rm processing-worker', self.events())
        self.check_images({key: value for key, value in OLD.items() if key != 'processing_worker'})

    def test_legacy_stack_without_compression_worker_removes_it_on_rollback(self):
        self.configure('compression_worker_failure', with_compression_worker=False)
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('compression-worker recreate failed', run.stderr)
        self.assertIn('original app images restored', run.stderr)
        self.assertEqual(self.ups(), ['up candidate backend', 'up candidate media-worker',
                                      'up candidate compression-worker', 'up rollback backend',
                                      'up rollback media-worker'])
        self.assertIn('rm compression-worker', self.events())
        self.check_images({key: value for key, value in OLD.items() if key != 'compression_worker'})

    def test_compression_worker_rollback_failure_blocks_another_release(self):
        self.configure('compression_worker_rollback_failure')
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('rollback incomplete or unhealthy', run.stderr)
        pending = self.state / f'{NAME}.pending'
        self.assertTrue((pending / 'rollback.yml').is_file())
        self.assertIn('compression-worker:', (pending / 'rollback.yml').read_text())
        self.assertIn('compression-worker=' + OLD['compression_worker'],
                      (pending / 'baseline').read_text())
        events = self.events()
        retry = self.invoke()
        self.assertIn('requires operator recovery', retry.stderr)
        self.assertEqual(self.events(), events)

    def test_worker_rollback_failure_blocks_another_release(self):
        self.configure('worker_rollback_failure')
        run = self.invoke()
        self.assertNotEqual(run.returncode, 0)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('rollback incomplete or unhealthy', run.stderr)
        self.assertTrue((self.state / f'{NAME}.pending' / 'rollback.yml').is_file())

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

    def test_external_transition_requires_confirmation_before_build(self):
        self.configure('success', mode='external-only')
        run = self.invoke()
        self.assertIn('requires --confirm-external-ready', run.stderr)
        self.assertNotIn('build', self.events())

    def test_external_mode_removes_executors_but_rolls_coordinators(self):
        self.configure('success', mode='external-only')
        run = self.invoke(confirm=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.check_images({k: v for k, v in NEW.items() if k not in ('media_worker', 'compression_worker', 'processing_worker')})
        self.assertIn('up candidate rendition-image-worker', self.events())
        self.assertIn('rm processing-worker', self.events())

    def test_external_failure_restores_previous_mode_and_workers(self):
        self.configure('frontend_failure', mode='external-only', old_mode='builtin-only')
        run = self.invoke(confirm=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('original app images restored', run.stderr)
        self.check_images(OLD)
        self.assertEqual(json.loads((self.base / 'docker.json').read_text())['running_mode'], 'builtin-only')

    def test_invalid_mode_fails_before_build(self):
        self.configure('success', mode='bad')
        self.assertIn('invalid backend WORKER_MODE', self.invoke().stderr)
        self.assertNotIn('build', self.events())


if __name__ == '__main__':
    unittest.main()
