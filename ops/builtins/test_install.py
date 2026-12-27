"""Installer contract tests; no backend, model, Docker or systemd calls."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location('builtin_install', Path(__file__).with_name('install.py'))
install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install)


def row(task, revision, worker_id):
    return {'workerId': worker_id, 'grant': {'task': task, 'modelId': 'test/Model', 'modelRevision': revision}}


class InstallerTest(unittest.TestCase):
    def test_two_face_profiles_bind_by_exact_tuple_and_write_isolated_units(self):
        rows = [row('face.analysis', 'A', 'worker-a'), row('face.analysis', 'S', 'worker-s'),
                row('image.ocr', 'v1', 'worker-ocr')]
        manifest = [{'name': r['workerId'], 'grant': r['grant']} for r in rows]
        secrets = install.prepare_credentials(manifest)
        installed = install.bind_credentials(rows[::-1], secrets)
        self.assertEqual(len({r['secret'] for r in installed}), 3)
        hashes = {install.grant_key(entry['grant']): entry['credentialHash'] for entry in manifest}
        for entry in installed:
            self.assertEqual(hashes[install.grant_key(entry['grant'])], hashlib.sha256(entry['secret'].encode()).hexdigest())
        groups = list(install.worker_groups(installed))
        a_id = hashlib.sha256(b'["face.analysis","test/Model","A"]').hexdigest()
        self.assertIn(f'9drive-face-{a_id}.service', {name for name, _, _, _ in groups})
        self.assertEqual(len({name for name, _, _, _ in groups}), 3)
        self.assertEqual(len({filename for _, filename, _, _ in groups}), 3)
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            with patch.object(install, 'DATA', home), patch.object(Path, 'home', return_value=home):
                for name, filename, group, face in groups:
                    unit = install.write_worker_group(group, release=home / 'snapshot', unit_name=name, filename=filename, face=face)
                    self.assertIn(filename, unit.read_text())
                    self.assertIn('MemoryMax=2G' if face else 'MemoryMax=10G', unit.read_text())
                    self.assertIn('CPUQuota=200%' if face else 'CPUQuota=600%', unit.read_text())
                    credentials = home / filename
                    self.assertEqual(stat.S_IMODE(os.stat(credentials).st_mode), 0o600)
                    self.assertEqual(json.loads(credentials.read_text()), group)
                    self.assertEqual(len(group), 1)

    def test_registration_reply_must_match_all_and_only_manifest_tuples(self):
        a = row('face.analysis', 'A', 'worker-a')
        s = row('face.analysis', 'S', 'worker-s')
        secrets = install.prepare_credentials([{'grant': a['grant']}, {'grant': s['grant']}])
        for rows in [[a], [a, a], [a, row('face.analysis', 's', 'worker-s')],
                     [a, {**s, 'workerId': a['workerId']}]]:
            with self.assertRaises(SystemExit):
                install.bind_credentials(rows, secrets)
        with self.assertRaises(SystemExit):
            install.prepare_credentials([{'grant': a['grant']}, {'grant': a['grant']}])

    def test_release_snapshot_includes_the_shared_profile_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            worker = root / 'worker'
            (worker / 'nine_drive_worker').mkdir(parents=True)
            (worker / 'examples/real_models').mkdir(parents=True)
            manifest = Path('contracts/ai/profiles.json')
            (root / manifest.parent).mkdir(parents=True)
            (root / manifest).write_text('[{"fixture": true}]')
            snapshot = root / 'snapshot'
            with patch.object(install, 'WORKER', worker), patch.dict(os.environ, {'AI_PROFILES': '[]'}):
                install.snapshot_worker(snapshot)
            self.assertEqual((snapshot / manifest).read_text(), (root / manifest).read_text())
            expanded = root / 'expanded'
            with patch.object(install, 'WORKER', worker), patch.dict(os.environ, {'AI_PROFILES': '[{"extra":true}]'}):
                install.snapshot_worker(expanded)
            self.assertEqual(json.loads((expanded / manifest).read_text()), [{'fixture': True}, {'extra': True}])


if __name__ == '__main__':
    unittest.main()
