"""Open the pinned tracker build for an agent: read-only, one instance, confined modules.

The agent never chooses the executable or the write mode: editing stays a human
choice (tools/open_tracker_readonly.py --allow-write). A module is named by its
path relative to one folder (default artifacts/agent-modules, modules/ in
the Windows package, override DNFT_MODULES_DIR). The tracker is never closed or asked to replace a module.
"""
import os
from pathlib import Path
import socket
import subprocess

import dnft_media
if os.name == 'nt':
    import dnft_windows
else:
    import fcntl
    import dnft_agent_panel
    from open_tracker_readonly import EXE, tracker_environment

TRACKER_NAME = 'dn-famitracker.exe'
SUFFIXES = ('.dnm', '.0cc', '.ftm')
STARTUP_CHECK = 1.0  # Seconds to notice an immediate Wine failure.
_CHILDREN = []  # Kept so finished trackers are reaped by the next call.


def modules_root():
    default = 'modules' if os.name == 'nt' else 'artifacts/agent-modules'
    return Path(os.environ.get('DNFT_MODULES_DIR') or dnft_media.REPO / default).resolve()


def module_path(value):
    """Resolve a relative module name; symlinks may not leave the modules folder."""
    if (type(value) is not str or not 1 <= len(value) <= 255 or not value.isprintable()
            or '\\' in value or ':' in value and os.name == 'nt' or Path(value).is_absolute() or '..' in Path(value).parts
            or Path(value).suffix.lower() not in SUFFIXES):
        raise ValueError('module must be a relative .dnm, .0cc or .ftm path inside the modules folder')
    base = modules_root()
    path = (base / value).resolve()
    if not path.is_relative_to(base):
        raise ValueError('module escapes the modules folder')
    if not path.is_file():
        raise FileNotFoundError(f'module {value!r} not found in {base}')
    return path


def _process_running():
    """Find any tracker, including one opened by hand without the bridge."""
    for entry in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            arguments = entry.read_bytes().split(b'\0')
        except OSError:
            continue  # The process ended or belongs to another user.
        if any(argument.replace(b'\\', b'/').rsplit(b'/', 1)[-1].lower() == TRACKER_NAME.encode()
               for argument in arguments):
            return True
    return False


def _port_in_use(port):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=1):
            return True
    except ConnectionRefusedError:
        return False
    except OSError:
        return True  # Unclear: never risk a second instance.


def start(config, module=None):
    path = None if module is None else module_path(module)
    if os.name == 'nt':
        if not dnft_windows.open_tracker(config, path):
            return {'state': 'already_running', 'module': None}
        return {'state': 'starting', 'write_enabled': False, 'module': module}
    if not EXE.is_file():
        raise FileNotFoundError('the pinned tracker build is not installed on this machine')
    if not (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
        raise RuntimeError('no desktop session available to show the tracker')
    # The lock makes check-then-launch atomic between agents.
    with open(EXE, 'rb') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        _CHILDREN[:] = [child for child in _CHILDREN if child.poll() is None]
        # A second instance could hand its module to the open editor, so never start one.
        if _process_running() or _port_in_use(config['port']):
            return {'state': 'already_running', 'module': None}
        argv = ['wine', str(EXE)] + ([dnft_media.wine_path(path)] if path else [])
        try:
            child = subprocess.Popen(argv, cwd=dnft_media.REPO, env=tracker_environment(config),
                                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            raise RuntimeError('Wine could not be started; check that it is installed') from None
        _CHILDREN.append(child)
        try:
            code = child.wait(timeout=STARTUP_CHECK)
        except subprocess.TimeoutExpired:
            dnft_agent_panel.launch()
            return {'state': 'starting', 'write_enabled': False, 'module': module}
        raise RuntimeError(f'the tracker closed at once (exit code {code})')
