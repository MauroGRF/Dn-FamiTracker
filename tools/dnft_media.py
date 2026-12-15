#!/usr/bin/env python3
"""Confined media workspace for agent renders, plus detached background tasks.

Every file lives under one fixed root (default artifacts/agent-media, override
DNFT_MEDIA_ROOT for tests). Agents name a job with a strict id, never a path.
Slow work (WAV render polling, corrscope, analysis) runs as a detached task so
each MCP call returns well inside client timeouts; status is read from JSON.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
JOB_ID = re.compile(r'[a-z0-9][a-z0-9-]{0,47}')
KIND = re.compile(r'[a-z][a-z0-9_]{0,31}')
CHANNEL_WAV = re.compile(r'(\d{2}) - (.+)\.wav')
LOG_TAIL = 2000
MEDIA_FLAG = 'DNFT_AGENT_MEDIA_DIR'  # Read once by the native tracker at startup.
_CHILDREN = {}  # pid -> Popen: polling reaps runners so they never linger as zombies.


def root():
    return Path(os.environ.get('DNFT_MEDIA_ROOT') or REPO / 'artifacts' / 'agent-media').resolve()


def wine_path(path):
    """Wine maps the POSIX root to drive Z:."""
    return "Z:" + str(path).replace("/", "\\")


def job_id(value):
    if type(value) is not str or JOB_ID.fullmatch(value) is None:
        raise ValueError('job id must be 1..48 chars of a-z, 0-9 and "-", starting with a letter or digit')
    return value


def job_dir(value, create=False):
    base = root()
    path = base / job_id(value)
    if path.is_symlink() or (path.exists() and path.resolve().parent != base):
        raise ValueError('job directory escapes the media root')
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def wav_inventory(value):
    """Return master.wav and NN - Name.wav channel files of a job, channels in NN order."""
    folder = job_dir(value) / 'wav'
    if not folder.is_dir():
        raise FileNotFoundError(f'job {value!r} has no wav folder')
    master = folder / 'master.wav'
    channels = sorted((p for p in folder.iterdir()
                       if p.is_file() and not p.is_symlink() and CHANNEL_WAV.fullmatch(p.name)),
                      key=lambda p: p.name)
    if not channels:
        raise FileNotFoundError(f'job {value!r} has no "NN - Name.wav" channel files')
    return {'master': master if master.is_file() and not master.is_symlink() else None, 'channels': channels}


def channel_label(path):
    match = CHANNEL_WAV.fullmatch(Path(path).name)
    return match.group(2) if match else Path(path).stem


def _state_path(value, kind):
    if type(kind) is not str or KIND.fullmatch(kind) is None:
        raise ValueError('invalid task kind')
    return job_dir(value) / 'tasks' / f'{kind}.json'


def _write(path, state):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(state))
    os.replace(temp, path)


def _alive(pid):
    if pid in _CHILDREN:
        return _CHILDREN[pid].poll() is None
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


def task_status(value, kind):
    path = _state_path(value, kind)
    if not path.is_file():
        return {'job': value, 'kind': kind, 'status': 'none'}
    state = json.loads(path.read_text())
    if state['status'] == 'running' and not _alive(state['runner_pid']):
        state.update(status='failed', exit_code=None, error='runner exited without recording a result')
    log = path.with_suffix('.log')
    state['log_tail'] = log.read_text(errors='replace')[-LOG_TAIL:] if log.is_file() else ''
    return state


def start_task(value, kind, argv, env=None, cwd=None, outputs=()):
    """Spawn argv detached; refuse while the same job/kind task is still running."""
    path = _state_path(value, kind)
    if path.is_file() and task_status(value, kind)['status'] == 'running':
        raise RuntimeError(f'{kind} task already running for job {value!r}')
    state = {'job': value, 'kind': kind, 'status': 'running', 'started': time.time(),
             'outputs': [str(o) for o in outputs], 'runner_pid': None}
    _write(path, state)
    runner = subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), '--run', str(path), '--', *map(str, argv)],
        cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, start_new_session=True)
    _CHILDREN[runner.pid] = runner
    state['runner_pid'] = runner.pid
    _write(path, state)
    return state


def _run(path, argv):
    path = Path(path)
    with open(path.with_suffix('.log'), 'wb') as log:
        try:
            code = subprocess.call(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
            error = None
        except OSError as exc:
            code, error = None, str(exc)
    for _ in range(20):  # The parent records runner_pid right after spawning.
        state = json.loads(path.read_text())
        if state.get('runner_pid'):
            break
        time.sleep(0.05)
    state.update(status='done' if code == 0 else 'failed', exit_code=code, finished=time.time())
    if error:
        state['error'] = error
    _write(path, state)
    return 0


if __name__ == '__main__':
    if len(sys.argv) >= 4 and sys.argv[1] == '--run' and sys.argv[3] == '--':
        sys.exit(_run(sys.argv[2], sys.argv[4:]))
    sys.exit('usage: dnft_media.py --run STATE.json -- COMMAND...')
