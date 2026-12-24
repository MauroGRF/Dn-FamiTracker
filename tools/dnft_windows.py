"""Open the packaged tracker on Windows with its private connection to the agents.

start-tracker.bat and start-tracker-editing.bat run this file. dnft_open uses the
same function, always without the editing permission.
"""
import argparse
import contextlib
import ctypes
from ctypes import wintypes
import msvcrt
import os
from pathlib import Path
import socket
import subprocess
import sys

from dnft_bridge_config import ConfigError, bridge_environment, load_config
from dnft_windows_private import DATA

REPO = Path(__file__).resolve().parents[1]
EXE = REPO / 'app/Dn-FamiTracker.exe'
STARTUP_CHECK = 1.0  # Seconds to notice a tracker that closes at once.
CLOSED, FAILED, TIED = 3, 4, 5


def tracker_environment(config, *, allow_write=False):
    """Build the tracker's environment; inherited bridge settings never leak into it."""
    base = {key: value for key, value in os.environ.items() if not key.upper().startswith('DNFT_')}
    env = bridge_environment(config, base)
    if allow_write:
        env['DNFT_BRIDGE_ALLOW_WRITE'] = '1'
    return env


@contextlib.contextmanager
def _lock():
    """Make check-then-launch atomic between agents."""
    with open(DATA / 'open.lock', 'a') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def _process_running():
    tasklist = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/tasklist.exe'
    try:
        found = subprocess.run([str(tasklist), '/FI', f'IMAGENAME eq {EXE.name}', '/FO', 'CSV', '/NH'],
                               stdin=subprocess.DEVNULL, capture_output=True, timeout=15, check=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError('could not check whether the tracker is already open') from None
    return EXE.name.lower().encode() in found.stdout.lower()


def _port_in_use(port):
    try:
        # Windows retries a refused local connection for about two seconds.
        with socket.create_connection(('127.0.0.1', port), timeout=5):
            return True
    except ConnectionRefusedError:
        return False
    except OSError:
        return True  # Unclear: never risk a second instance.


def open_tracker(config, module=None, *, allow_write=False, by_hand=False):
    """Start one tracker; False means one was already open and nothing was started.

    by_hand accepts a tracker that closes together with the window it was opened from.
    """
    if not EXE.is_file():
        raise FileNotFoundError('the tracker is missing from the app folder; unzip the package again')
    with _lock():
        # A second instance could hand its module to the open editor, so never start one.
        if _process_running() or _port_in_use(config['port']):
            return False
        code = _run_starter(module, by_hand, tracker_environment(config, allow_write=allow_write))
    if code == CLOSED:
        raise RuntimeError('the tracker closed at once')
    if code == TIED:
        raise RuntimeError('the tracker would close together with this agent and could lose unsaved work; '
                           'ask the user to open start-tracker.bat')
    if code:
        raise RuntimeError('Windows could not start the tracker; ask the user to open start-tracker.bat')
    return True


def _run_starter(module, by_hand, env):
    """Start the tracker from a short-lived process, so closing the agent does not close it."""
    argv = [sys.executable, str(Path(__file__).resolve()), '--spawn-by-hand' if by_hand else '--spawn',
            *([str(module)] if module else [])]
    options = dict(env=env, timeout=30, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        try:
            return subprocess.run(argv, creationflags=subprocess.CREATE_NO_WINDOW
                                  | subprocess.CREATE_BREAKAWAY_FROM_JOB, **options).returncode
        except PermissionError:  # The job of the caller does not let its programs outlive it.
            if not by_hand:
                return TIED
            return subprocess.run(argv, creationflags=subprocess.CREATE_NO_WINDOW, **options).returncode
    except subprocess.TimeoutExpired:
        return FAILED


def _tied():
    """Whether this process still belongs to a job that ends its programs: jobs can be nested."""
    kernel = ctypes.WinDLL('kernel32')
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    kernel.QueryInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
                                                 ctypes.c_void_p]
    inside = wintypes.BOOL()
    if not kernel.IsProcessInJob(kernel.GetCurrentProcess(), None, ctypes.byref(inside)):
        return True
    if not inside:
        return False
    limits = ctypes.create_string_buffer(144)  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION on 64-bit Windows.
    if not kernel.QueryInformationJobObject(None, 9, limits, len(limits), None):
        return True
    return bool(ctypes.c_uint32.from_buffer(limits, 16).value & 0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE


def _spawn(module, by_hand):
    if not by_hand and _tied():
        return TIED
    try:
        child = subprocess.Popen([str(EXE), *module], cwd=EXE.parent, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                 creationflags=subprocess.CREATE_NEW_PROCESS_GROUP)
    except OSError:
        return FAILED
    try:
        child.wait(timeout=STARTUP_CHECK)
    except subprocess.TimeoutExpired:
        return 0
    return CLOSED


def main():
    if sys.argv[1:2] in (['--spawn'], ['--spawn-by-hand']):
        return _spawn(sys.argv[2:3], sys.argv[1] == '--spawn-by-hand')
    parser = argparse.ArgumentParser(description='Open Dn-FamiTracker connected to your agents.', allow_abbrev=False)
    parser.add_argument('--allow-write', action='store_true', help='let agents edit the open song (default: read only)')
    args = parser.parse_args()
    try:
        opened = open_tracker(load_config(), allow_write=args.allow_write, by_hand=True)
    except (ConfigError, OSError, RuntimeError) as error:
        print(f'Dn-FamiTracker was not opened: {error}', file=sys.stderr)
        return 1
    if not opened:
        print('Dn-FamiTracker is already open. Close it first and try again.\n'
              f'If it is not open, another program is using its port: delete {DATA} and run setup.bat.',
              file=sys.stderr)
        return 1
    print('Opening Dn-FamiTracker.', 'Agents can edit the song.' if args.allow_write else 'Agents can only read.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
