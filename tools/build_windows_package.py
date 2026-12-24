"""Build the Windows package: tracker, portable Python with its packages, and setup.

Runs on Windows, because the packages to install depend on the system:
    python tools/build_windows_package.py --app TRACKER_FOLDER --commit SHA --out FOLDER
"""
import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

REPO = Path(__file__).resolve().parents[1]
SOURCE = 'https://github.com/MauroGRF/Dn-FamiTracker'
PYTHON = '3.14.11'
PYTHON_SHA256 = '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964'
TOOLS = ('agent_bridge_probe.py', 'dnft_bridge_config.py', 'dnft_media.py', 'dnft_open.py', 'dnft_setup.py',
         'dnft_windows.py', 'dnft_windows_private.py')
APP = ('Dn-FamiTracker.exe', 'Dn-FamiTracker.chm', 'CHANGELOG.md', 'Readme.txt', 'demo')
LICENSES = ('LICENSE.md', 'LICENSE-GPLv2.txt', 'LICENSE-GPLv3.txt')


def portable_python(target, archive=None):
    """Unpack the official portable Python after checking it; it needs no installation."""
    with tempfile.TemporaryDirectory() as scratch:
        if archive is None:
            archive = Path(scratch) / 'python.zip'
            urllib.request.urlretrieve(
                f'https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip', archive)
        if hashlib.sha256(Path(archive).read_bytes()).hexdigest() != PYTHON_SHA256:
            raise SystemExit('The portable Python download does not match its published checksum.')
        with zipfile.ZipFile(archive) as content:
            content.extractall(target)
    version = ''.join(PYTHON.split('.')[:2])
    # This Python ignores the folder of the script and the user's own Python settings.
    (target / f'python{version}._pth').write_text(f'python{version}.zip\n.\nLib\\site-packages\n..\\tools\nimport site\n')


def build(app, commit, out, archive=None, install=True):
    if not re.fullmatch('[0-9a-f]{40}', commit):
        raise SystemExit('--commit must be the full commit identifier.')
    if out.exists():
        raise SystemExit(f'{out} already exists.')
    for name in APP + LICENSES:
        if not (app / name).exists():
            raise SystemExit(f'{name} is missing from {app}.')
    (out / 'app').mkdir(parents=True)
    for name in APP + LICENSES:
        copy = shutil.copytree if (app / name).is_dir() else shutil.copy2
        copy(app / name, out / 'app' / name)
    for name in LICENSES:
        shutil.copy2(app / name, out / name)
    (out / 'tools').mkdir()
    for path in [REPO / 'tools' / name for name in TOOLS] + sorted((REPO / 'tools').glob('dnft_mcp*.py')):
        shutil.copy2(path, out / 'tools' / path.name)
    (out / 'modules').mkdir()
    (out / 'modules/README.txt').write_text('Agents can open the songs in this folder by name.\n', newline='\r\n')
    for path in (REPO / 'packaging/windows').iterdir():
        (out / path.name).write_text(path.read_text('ascii'), 'ascii', newline='\r\n')
    (out / 'SOURCE.txt').write_text(
        'Modified, unofficial version of Dn-FamiTracker.\n'
        f'Complete source code of this build:\n{SOURCE}/tree/{commit}\n', newline='\r\n')
    portable_python(out / 'python', archive)
    if install:
        subprocess.run([sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check', '--no-compile',
                        '--only-binary', ':all:', '--python-version', PYTHON, '--platform', 'win_amd64',
                        '--target', str(out / 'python/Lib/site-packages'),
                        '-r', str(REPO / 'tools/requirements-windows.txt')], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--app', type=Path, required=True, help='unpacked x64 Release build of the tracker')
    parser.add_argument('--commit', required=True, help='full identifier of the commit that was built')
    parser.add_argument('--out', type=Path, required=True, help='new folder to create')
    arguments = parser.parse_args()
    build(arguments.app, arguments.commit, arguments.out)


if __name__ == '__main__':
    main()
