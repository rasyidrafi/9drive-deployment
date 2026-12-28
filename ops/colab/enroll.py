"""Run once on the trusted owner machine. Never print credentials."""
from getpass import getpass
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / '9drive' / 'worker'))
from nine_drive_worker.client import Client, Config, WorkerError
from nine_drive_worker.credentials import enroll, open_credential

HERE = Path(__file__).resolve().parent


def main():
    os.umask(0o077)
    folder = Path.home() / '.config/9drive/colab'
    if folder.is_symlink() or folder.stat().st_uid != os.getuid() or folder.stat().st_mode & 0o077:
        raise SystemExit('Use a private configuration directory (0700).')
    settings = dict(line.split('=', 1) for line in (folder / 'worker.env').read_text().splitlines()
                    if line and not line.startswith('#'))
    path = folder / settings['NINE_DRIVE_CREDENTIAL_FILE']
    if path.parent != folder or path.is_symlink():
        raise SystemExit('Use a credential filename in the private configuration directory.')
    url = settings['NINE_DRIVE_WORKER_URL']
    if not url.startswith('https://'):
        raise SystemExit('HTTPS required.')
    os.environ['NINE_DRIVE_WORKER_URL'] = url
    os.environ['NINE_DRIVE_GRANTS'] = (HERE / 'grants.manifest').read_text()
    os.environ['AI_PROFILES'] = (HERE / 'profiles.manifest').read_text()
    config = Config.from_env()
    if not path.exists():
        if not sys.stdin.isatty():
            raise SystemExit('Run interactively to enter a one-time enrollment token.')
        enroll(Client(config), path, getpass('Six-task enrollment token: ').strip())
    with open_credential(path, config):
        print('Private credential ready. Colab secret name:', settings['COLAB_SECRET_NAME'])


if __name__ == '__main__':
    try:
        main()
    except (WorkerError, OSError, KeyError, ValueError) as error:
        raise SystemExit('Check configuration and enrollment: ' + type(error).__name__) from None
