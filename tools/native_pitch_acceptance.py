#!/usr/bin/env python3
"""Isolated pitch acceptance: preflight/prepare by default, explicit startup only.

--startup-only launches a private authenticated display, fresh Wine namespace,
an owned native controller/tracker, and official SDK read calls; never edits.
Full --run remains reserved and fails closed. Parent review precedes native use.
"""
import argparse
import asyncio
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import secrets
import selectors
import shutil
import socket
import subprocess
import struct
import sys
import threading
import time

try:
    from dnft_bridge_config import load_config, bridge_environment
except ModuleNotFoundError:
    from tools.dnft_bridge_config import load_config, bridge_environment

REPO = Path(__file__).resolve().parents[1]
BASE = REPO / 'artifacts/controlled-pitch-acceptance'
CANDIDATE = REPO / 'artifacts/controlled-mcp-pitch/e79ddb52/app/Dn-FamiTracker.exe'
CANDIDATE_SHA256 = 'a5f8c8fb6e0f7c5a1a4c101d06b52f5273ba6803746b1cbac3bc0dec8cc86ac2'
CONTROLLER = BASE / 'build/native_pitch_controller.exe'
CONTROLLER_SHA256 = '30cc339be1551c1de506a252c8d08c9b16ce86ae476bf604c0bb7a3a910a396f'
SDK_PYTHON = REPO / 'artifacts/mcp-venv/bin/python'
NOT_RUN = 'NOT RUN: full S1-S6 editing acceptance has not executed.'
RUNTIME_PENDING = 'NOT RUN: full editing matrix is not implemented; --startup-only is read-only P1 only.'
HOST_INPUT_REFUSAL = 'host input guard rejected candidate or fixture; owned preparation preserved.'
TOOLS = ('wine', 'Xvfb', 'x86_64-w64-mingw32-gcc')
HEADER = b'FamiTracker Module' + struct.pack('<I', 0x0450)
# On-disk 0.5.0 effect IDs, not an assertion about loaded native raw bytes.
# Speed, jump, skip and halt have stable entries in EFF_CONVERSION_050.
FILE_EFFECTS = bytes((1, 6, 2, 1, 3, 2, 4, 1))
PHASES = (
    ('P0', 0, 'prepared-only', 'Verify candidate and construct disposable fixtures; no native evidence.'),
    ('P1', 120, 'startup-only-implemented-not-run', 'Explicit read-only startup-only transaction; parent native execution pending.'),
    ('P2', 90, 'not-implemented', 'Official MCP SDK: native capability, loaded raw cells, shared references, single edit and no-op.'),
    ('P3', 90, 'not-implemented', 'Native navigation/Undo/Redo; dirty, no-op redo preservation, conflicts and rejection history.'),
    ('P4', 90, 'not-implemented', 'B1 real pattern-length edit, fresh context, undo preserves dirty baseline.'),
    ('P5', 90, 'not-implemented', 'B2 owned confirmed unique-pattern command; replacement load and old identity rejection.'),
    ('P6', 60, 'not-implemented', 'Representative original eleven reads, owned save/close and bounded cleanup.'),
)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def no_symlink_path(path):
    """Reject every symlink component below the trusted, resolved repository."""
    try:
        parts = path.relative_to(REPO).parts
    except ValueError:
        raise ValueError('path is outside the repository') from None
    cursor = REPO
    for part in parts:
        cursor /= part
        if cursor.is_symlink():
            raise ValueError('symlink path components are forbidden')


def validate_host_inputs(root):
    """Read-only POSIX guard for the fixed candidate and owned fixture, before Wine."""
    try:
        root = Path(root)  # Do not resolve away the very symlinks we must reject.
        if root.parent != BASE:
            raise ValueError
        for path in (CANDIDATE, root / 'fixtureA.ftm'):
            if not path.is_absolute() or '..' in path.parts:
                raise ValueError
            no_symlink_path(path)
            if not path.is_file():
                raise ValueError
    except (OSError, ValueError):
        raise ValueError(HOST_INPUT_REFUSAL) from None


def checked_root(value):
    root = Path(value)
    if not root.is_absolute():
        root = REPO / root
    # Do not resolve first: that would erase both symlinks and traversal spelling.
    if (root.parent != BASE or not root.name or len(root.name) > 120 or root.name.startswith('.') or
            any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789-' for c in root.name)):
        raise ValueError('run root must be a fresh direct child of artifacts/controlled-pitch-acceptance')
    if root.exists() or root.is_symlink():
        raise ValueError('run root already exists or is a symlink')
    no_symlink_path(root)
    return root


def prerequisites():
    """Read-only checks, deliberately no version subprocesses or Wine bootstrap."""
    no_symlink_path(CANDIDATE)
    if not CANDIDATE.is_file() or digest(CANDIDATE) != CANDIDATE_SHA256:
        raise ValueError('verified tracker candidate unavailable or hash mismatch')
    missing = [name for name in TOOLS if shutil.which(name) is None]
    if missing:
        raise ValueError('missing prerequisites: ' + ', '.join(missing))
    # Python virtualenv executables commonly are symlinks; never execute here.
    if not SDK_PYTHON.is_file() or importlib.util.find_spec('mcp') is None:
        raise ValueError('project MCP SDK interpreter unavailable; use artifacts/mcp-venv/bin/python')
    no_symlink_path(CONTROLLER)
    if not CONTROLLER.is_file() or digest(CONTROLLER) != CONTROLLER_SHA256:
        raise ValueError('verified controller unavailable or hash mismatch')
    return {'candidate_sha256': CANDIDATE_SHA256, 'controller_sha256': CONTROLLER_SHA256}


def block(name, version, payload):
    encoded = name.encode('ascii')
    if not 0 < len(encoded) < 16 or len(payload) > 0x80000:
        raise ValueError('invalid fixture block')
    return encoded.ljust(16, b'\0') + struct.pack('<II', version, len(payload)) + payload


def ints(*values):
    return struct.pack('<' + 'i' * len(values), *values)


def fixture(variant):
    """Small FTM v0x0450: two subtunes; two frames share pattern zero.

    PARAMS v6, HEADER v3, FRAMES v3, PATTERNS v4. Four visible effects
    avoid v6 hidden-effect serialization. Rows 0/1 are existing tonal cells;
    row 2 is release, row 3 halt, row 4 blank; channels 3/4 look tonal but
    are noise/DPCM. Unassigned instrument 64 avoids all instrument/audio data.
    """
    if variant not in ('A', 'B'):
        raise ValueError('fixture variant must be A or B')
    params = b'\0' + ints(5, 0, 0, 1, 4, 16, 32)
    header = b'\1' + (f'Fixture {variant} one\0Fixture {variant} two\0').encode('ascii')
    header += b''.join(bytes((channel, 3, 3)) for channel in range(5))
    frames = b''.join(ints(2, 6, 150, 16) + bytes(10) for _ in range(2))
    patterns = bytearray()
    for track in range(2):
        for channel in range(5):
            # Distinct track/channel sentinels, and B differs from A at both pitches.
            pitch = 1 + track + channel + (5 if variant == 'B' else 0)
            rows = [(0, pitch, 3), (1, pitch + 1, 4)]
            if channel == 0:
                rows += [(2, 13, 0), (3, 14, 0)]
            patterns += ints(track, channel, 0, len(rows))
            for row, note, octave in rows:
                patterns += ints(row) + bytes((note, octave, 64, 10)) + FILE_EFFECTS
    return HEADER + block('PARAMS', 6, params) + block('HEADER', 3, header) + block('FRAMES', 3, frames) + block('PATTERNS', 4, patterns) + b'END'


def manifest(hashes):
    return {
        'schema': 1, 'executed': False, 'verdict': 'NOT RUN',
        'specs': {s: 'native acceptance pending' for s in ('S1', 'S2', 'S3', 'S4', 'S5', 'S6')},
        **hashes,
        'fixtures': {f'fixture{v}.ftm': {'sha256': hashlib.sha256(fixture(v)).hexdigest(),
                                      'native_loaded': False} for v in ('A', 'B')},
        'phases': [dict(id=p, deadline_seconds=t, state=s, purpose=d) for p, t, s, d in PHASES],
        'proposed_runtime_deadline_seconds': 660,
        'runtime_launch_enabled': False,
        'limits': ['No native behavior established by fixture generation or cross-compilation.',
                   'No cross-SelectTrack undo guarantee; native history is finite (64 entries).',
                   'No retry after an unknown write outcome; readback is not attribution.',
                   'All bridge credential holders can write while native opt-in is enabled.'],
    }


def prepare(root, hashes):
    """All validation precedes this one shared creation step. No credentials exist."""
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    for variant in ('A', 'B'):
        with (root / f'fixture{variant}.ftm').open('xb') as stream:
            stream.write(fixture(variant))
    with (root / 'preparation.json').open('x', encoding='utf-8') as stream:
        json.dump(manifest(hashes), stream, indent=2)
        stream.write('\n')


def isolated_environment(root, display):
    """Construct from constants and owned paths; never copy the caller environment."""
    return {
        'PATH': '/usr/bin:/bin', 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8',
        # Override every POSIX default inherited by the official SDK as well.
        'USER': 'dnft-fixture', 'LOGNAME': 'dnft-fixture', 'SHELL': '/bin/false', 'TERM': 'dumb',
        'HOME': str(root / 'home'), 'XDG_CONFIG_HOME': str(root / 'config'),
        'XDG_CACHE_HOME': str(root / 'cache'), 'XDG_DATA_HOME': str(root / 'data'),
        'XDG_RUNTIME_DIR': str(root / 'runtime'), 'TMPDIR': str(root / 'tmp'),
        'TEMP': str(root / 'tmp'), 'TMP': str(root / 'tmp'),
        'WINEPREFIX': str(root / 'wine-prefix'), 'WINEARCH': 'win64',
        'WINEDLLOVERRIDES': 'mscoree,mshtml=', 'WINEDEBUG': '-all',
        'DISPLAY': ':' + str(display), 'XAUTHORITY': str(root / 'private/Xauthority'),
        'PYTHONDONTWRITEBYTECODE': '1', 'PYTHONNOUSERSITE': '1',
    }


def startup_preflight():
    # Xvfb owns the actual server lock. A collision, including a race after this
    # check, fails this invocation; never delete existing locks or try another ID.
    display = 1000 + secrets.randbelow(50000)
    if any(os.path.lexists(p) for p in (f'/tmp/.X{display}-lock', f'/tmp/.X11-unix/X{display}')):
        raise ValueError('isolated display collision; no processes or root created')
    return display


def authority(display, cookie):
    # Xauthority FamilyWild (65535) matches only our secret cookie/display.
    fields = (b'', str(display).encode('ascii'), b'MIT-MAGIC-COOKIE-1', cookie)
    return struct.pack('>H', 65535) + b''.join(struct.pack('>H', len(f)) + f for f in fields)


def windows_path(path):
    return 'Z:' + str(path).replace('/', '\\')


def startup_registry():
    # Actual source: Settings.cpp General/Check for new versions, Single instance,
    # Wave preview; Sound/Volume. No native no-audio flag exists. Wine's fresh
    # Drivers/Audio empty list disables host audio; known WASAPI dialog is handled.
    return ('Windows Registry Editor Version 5.00\r\n\r\n'
            '[HKEY_CURRENT_USER\\Software\\Dn-FamiTracker\\General]\r\n'
            '"Check for new versions"=dword:00000000\r\n'
            '"Single instance"=dword:00000000\r\n'
            '"Wave preview"=dword:00000000\r\n'
            '[HKEY_CURRENT_USER\\Software\\Dn-FamiTracker\\Sound]\r\n'
            '"Volume"=dword:00000000\r\n'
            '[HKEY_CURRENT_USER\\Software\\Wine\\Drivers]\r\n'
            '"Audio"=""\r\n')


class Capture:
    """Drain bounded diagnostics in memory. Never write unredacted subprocess logs."""
    def __init__(self, stream):
        self.stream, self.data, self.truncated = stream, bytearray(), False
        self.thread = threading.Thread(target=self.read, daemon=True)
        self.thread.start()

    def read(self):
        try:
            read = getattr(self.stream, 'read1', self.stream.read)
            while chunk := read(4096):
                available = max(0, 65536 - len(self.data))
                self.data.extend(chunk[:available])
                self.truncated |= len(chunk) > available
        except (OSError, ValueError):
            pass
        finally:
            self.stream.close()


def controller_diagnostics(message):
    """Only bounded readiness/retained-HANDLE observations, never raw window data."""
    result = {}
    for key in ('input_idle_result', 'input_idle_error', 'pre_wait_result', 'pre_exit_code',
                'pre_exit_error', 'post_exit_code', 'post_exit_error'):
        if key in message:
            value = message[key]
            if type(value) is not int or not 0 <= value <= 0xffffffff:
                raise ValueError('invalid controller DWORD')
            result[key] = value
    for key in ('pre_signaled', 'pre_active', 'pre_exit_valid', 'post_exit_valid'):
        if key in message:
            if type(message[key]) is not bool:
                raise ValueError('invalid controller boolean')
            result[key] = message[key]
    for key, allowed in (('main_class_kind', ('mfc_frame_140s', 'afx_dynamic', 'none')),
                         ('readiness_failure', ('none', 'child_exited', 'modal_failure', 'main_window_missing')),
                         ('closure_method', ('already_exited', 'wm_close', 'terminate'))):
        if key in message:
            if type(message[key]) is not str or message[key] not in allowed:
                raise ValueError('invalid controller enum')
            result[key] = message[key]
    return result


class Startup:
    """One concrete transaction. Own Linux handles never consume a Windows PID."""
    def __init__(self, root, display):
        self.root, self.display = root, display
        self.started = time.monotonic()
        self.end = self.started + 115  # Five seconds margin below the 120s contract.
        self.resources, self.captures, self.events = [], [], []
        self.secrets = []
        self.controller = None
        self.buffer = b''
        self.closed = False

    def budget(self, maximum, cleanup=False):
        remaining = self.end - time.monotonic() - (0 if cleanup else 20)
        if remaining <= 0:
            raise TimeoutError('startup deadline')
        return min(maximum, remaining)

    def event(self, name, **data):
        self.events.append(dict(event=name, **data))

    def spawn(self, name, argv, env, protocol=False):
        process = subprocess.Popen(argv, cwd=REPO, env=env, stdin=subprocess.PIPE if protocol else subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        self.resources.append((name, process))  # Record immediately, before any I/O.
        self.captures.append((name + '-stderr', Capture(process.stderr)))
        if not protocol:
            self.captures.append((name + '-stdout', Capture(process.stdout)))
        self.event('spawned', component=name, linux_pid=process.pid)
        return process

    def protocol(self, wanted, maximum=15, cleanup=False):
        until = time.monotonic() + self.budget(maximum, cleanup)
        with selectors.DefaultSelector() as selector:
            selector.register(self.controller.stdout, selectors.EVENT_READ)
            while time.monotonic() < until:
                while b'\n' in self.buffer:
                    line, self.buffer = self.buffer.split(b'\n', 1)
                    message = json.loads(line)
                    if type(message) is not dict or type(message.get('event')) is not str:
                        raise ValueError('controller protocol')
                    event = message['event']
                    # No path, token, full environment or arbitrary diagnostics cross this boundary.
                    if event not in ('started', 'ready', 'status', 'closed', 'known_audio_dialog_dismissed'):
                        failures = ('unknown_owned_modal', 'candidate_or_fixture_refused', 'create_process_failed',
                                    'job_setup_failed', 'child_job_failed')
                        code = message.get('win32_error')
                        self.event('controller_failure', classification=event if event in failures else 'invalid-event',
                            owned_window_class='#32770' if event == 'unknown_owned_modal' else None,
                            win32_error=code if type(code) is int and 0 <= code <= 0xffffffff else None)
                        raise RuntimeError('owned controller failure')
                    diagnostics = controller_diagnostics(message) if event in ('ready', 'closed') else {}
                    self.event('controller', classification=event, **diagnostics)
                    if event == 'closed':
                        self.closed = True
                        if message.get('forced') is not False:
                            raise RuntimeError('forced tracker cleanup')
                    if event == wanted:
                        if event in ('ready', 'status') and message.get('ok') is not True:
                            raise RuntimeError('controller rejected stage')
                        return message
                if len(self.buffer) > 4096:
                    raise ValueError('oversized controller reply')
                ready = selector.select(max(0, until - time.monotonic()))
                if ready:
                    chunk = os.read(self.controller.stdout.fileno(), 4096)
                    if not chunk:
                        raise RuntimeError('controller EOF')
                    self.buffer += chunk
        raise TimeoutError('controller stage deadline')

    def display_ready(self, process, cookie):
        until = time.monotonic() + self.budget(8)
        while time.monotonic() < until:
            if process.poll() is not None:
                raise RuntimeError('private display exited')
            path = f'/tmp/.X11-unix/X{self.display}'
            if os.path.exists(path):
                with socket.socket(socket.AF_UNIX) as client:
                    client.settimeout(self.budget(2))
                    client.connect(path)
                    auth = b'MIT-MAGIC-COOKIE-1'
                    packet = struct.pack('<BBHHHHH', ord('l'), 0, 11, 0, len(auth), len(cookie), 0)
                    packet += auth + bytes((-len(auth)) % 4) + cookie + bytes((-len(cookie)) % 4)
                    client.sendall(packet)
                    # A successful X11 setup proves our private cookie was accepted.
                    if client.recv(8)[:1] != b'\1':
                        raise RuntimeError('private display authentication failed')
                if process.poll() is not None:
                    raise RuntimeError('private display collision')
                self.event('display_authenticated')
                return
            time.sleep(0.05)  # Readiness observation, not a launch/request retry.
        raise TimeoutError('display startup deadline')

    async def sdk_reads(self, env, config):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client
        read_fd, write_fd = os.pipe()
        capture = Capture(os.fdopen(read_fd, 'rb', buffering=0))
        self.captures.append(('sdk-stderr', capture))
        with os.fdopen(write_fd, 'wb', buffering=0) as diagnostics:
            params = StdioServerParameters(command=str(SDK_PYTHON),
                args=[str(REPO / 'tools/dnft_mcp.py'), '--config', str(config)],
                env=env, cwd=str(REPO))
            async with asyncio.timeout(self.budget(18)):
                async with stdio_client(params, errlog=diagnostics) as (read, write):
                    async with ClientSession(read, write, read_timeout_seconds=4) as client:
                        await client.initialize()
                        results = {}
                        calls = (('dnft_ping', {}), ('dnft_status', {}),
                            ('dnft_track_context', {'track': 0, 'channel_start': 0}),
                            ('dnft_edit_context', {'track': 0, 'channel': 0, 'pattern': 0, 'row': 0}))
                        for name, arguments in calls:
                            result = await client.call_tool(name, arguments)
                            if result.is_error or type(result.structured_content) is not dict:
                                text = '\n'.join(getattr(part, 'text', '') for part in getattr(result, 'content', []))
                                self.event('native_read_failed', tool=name,
                                    diagnostic=sanitize_diagnostics(text[:4096].encode('utf-8'), self.secrets))
                                raise RuntimeError('native read rejected')
                            results[name] = result.structured_content
                        try:
                            check_observation(results)
                        except ValueError as exc:
                            known = ('native ping mismatch', 'native document mismatch', 'native track mismatch',
                                     'native fixture context mismatch')
                            self.event('native_observation_mismatch', classification=str(exc) if str(exc) in known else 'invalid native data')
                            raise
                        self.event('native_reads_verified', write_enabled=False, modified=False,
                            frames=results['dnft_edit_context']['frames'],
                            cell=results['dnft_edit_context']['expected_cell'],
                            document_id=results['dnft_edit_context']['document_id'])

    def run(self):
        self.budget(1)
        for name in ('home', 'config', 'cache', 'data', 'runtime', 'tmp', 'wine-prefix', 'private'):
            (self.root / name).mkdir(mode=0o700)
        cookie = secrets.token_bytes(16)
        self.secrets.append(cookie.hex())
        config_path = self.root / 'private/bridge.json'
        config = load_config(config_path, create=True)  # Existing shared invariants, not a second schema/writer.
        self.secrets.append(config['token'])
        env = isolated_environment(self.root, self.display)
        client_env = bridge_environment(config, env)
        auth_path = self.root / 'private/Xauthority'
        fd = os.open(auth_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(authority(self.display, cookie))
        display = self.spawn('xvfb', [shutil.which('Xvfb'), ':' + str(self.display),
            '-screen', '0', '1024x768x24', '-nolisten', 'tcp', '-auth', str(auth_path), '-noreset'], env)
        self.display_ready(display, cookie)
        registry = self.root / 'startup.reg'
        registry.write_bytes(startup_registry().encode('utf-16'))
        bootstrap = self.spawn('wine-bootstrap', [shutil.which('wine'), 'regedit', '/S', windows_path(registry)], env)
        if bootstrap.wait(timeout=self.budget(45)) != 0:
            raise RuntimeError('fresh prefix configuration failed')
        self.event('fresh_prefix_configured')
        self.controller = self.spawn('controller', [shutil.which('wine'), str(CONTROLLER),
            '--startup-only', self.root.name], client_env, protocol=True)
        self.protocol('ready', 22)
        self.controller.stdin.write(b'status\n')
        self.controller.stdin.flush()
        self.protocol('status', 3)
        asyncio.run(self.sdk_reads(client_env, config_path))

    def cleanup(self):
        ok = True
        if self.controller is not None and self.controller.poll() is None:
            try:
                self.controller.stdin.write(b'close\n')
                self.controller.stdin.flush()
                self.protocol('closed', 9, cleanup=True)
                if self.controller.wait(timeout=self.budget(2, cleanup=True)) != 0:
                    ok = False
            except (OSError, ValueError, RuntimeError, TimeoutError, subprocess.TimeoutExpired):
                self.event('controller_close_failed')
                ok = False
        elif self.controller is not None and not self.closed:
            self.event('controller_exited_before_close')
            ok = False
        for name, process in reversed(self.resources):
            if process.poll() is None:
                # Normal Xvfb shutdown is SIGTERM to only our retained Linux handle.
                if name != 'xvfb':
                    ok = False
                    self.event('forced_linux_cleanup', component=name)
                try:
                    process.terminate()
                    process.wait(timeout=self.budget(2, cleanup=True))
                except (OSError, TimeoutError, subprocess.TimeoutExpired):
                    ok = False
                    try:
                        process.kill()
                        process.wait(timeout=self.budget(1, cleanup=True))
                    except (OSError, TimeoutError, subprocess.TimeoutExpired):
                        self.event('owned_process_cleanup_incomplete', component=name)
            # Capture owns its own read stream. Closing a BufferedReader from
            # another thread could block forever on an inherited Wine pipe.
            for stream in (process.stdin, process.stdout if name == 'controller' else None):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:
                        ok = False
                        self.event('pipe_close_failed', component=name)
        for name, capture in self.captures:
            capture.thread.join(timeout=min(0.1, max(0, self.end - time.monotonic())))
            text = sanitize_diagnostics(bytes(capture.data), self.secrets)
            self.event('diagnostics', component=name, text=text,
                truncated=capture.truncated, pipe_still_open=capture.thread.is_alive())
        self.event('wine_background_limit', detail='Unretained Wine services are not enumerated or killed; fresh prefix preserved.')
        return ok


def sanitize_diagnostics(raw, secrets_to_hide):
    text = raw.decode('utf-8', errors='replace')
    for secret in secrets_to_hide:
        text = text.replace(secret, '[REDACTED]')
    # Keep diagnostic prose, not accidentally printed config/environment records.
    return '\n'.join('[REDACTED CONFIG/ENVIRONMENT RECORD]' if
        any(marker in line for marker in ('"token"', "'token'", 'DNFT_BRIDGE_', 'WINEPREFIX',
            'XAUTHORITY', 'HOME=', '"HOME"', "'HOME'", 'WINEDLLOVERRIDES')) else line
        for line in text.splitlines())


def check_observation(results):
    if results['dnft_ping'] != {'ok': True, 'protocol': 1, 'reply': 'pong'}:
        raise ValueError('native ping mismatch')
    status = results['dnft_status']
    expected = dict(loaded=True, modified=False, selected_track=0, track_count=2,
                    channel_count=5, pattern_length=16, frame_count=2)
    if any(type(status.get(k)) is not type(v) or status.get(k) != v for k, v in expected.items()):
        raise ValueError('native document mismatch')
    track = results['dnft_track_context']
    if any(track.get(k) != v for k, v in dict(track=0, track_count=2, channel_count=5,
                                            pattern_length=16, frame_count=2).items()):
        raise ValueError('native track mismatch')
    context = results['dnft_edit_context']
    raw = context.get('expected_cell')
    if (context.get('write_enabled') is not False or context.get('frames') != [0, 1] or
        type(raw) is not str or len(raw) != 24 or
        context.get('cell', {}).get('raw') != raw or
        bytes.fromhex(raw)[:4] != bytes((1, 3, 64, 10)) or
        bytes.fromhex(raw)[4:] != FILE_EFFECTS or
        type(context.get('document_id')) is not str or len(context['document_id']) != 32):
        raise ValueError('native fixture context mismatch')


def startup_only(root, hashes, display):
    runtime = Startup(root, display)
    prepare(root, hashes)
    validate_host_inputs(root)
    passed = False
    try:
        runtime.run()
        passed = True
    except Exception as exc:
        # Preserve stage/type and sanitized subprocess diagnostics, never exception
        # repr (SDK errors may contain arbitrary peer payloads or credentials).
        runtime.event('startup_failed', error_type=type(exc).__name__)
    finally:
        try:
            passed = runtime.cleanup() and passed
        except Exception as exc:
            passed = False
            runtime.event('cleanup_failed', error_type=type(exc).__name__)
        report = dict(schema=1, p1='PASS' if passed else 'FAIL', overall='NOT RUN',
            editing_attempted=False, elapsed_seconds=round(time.monotonic() - runtime.started, 3),
            candidate_sha256=hashes['candidate_sha256'], controller_sha256=hashes['controller_sha256'],
            events=runtime.events)
        with (root / 'startup.json').open('x', encoding='utf-8') as stream:
            json.dump(report, stream, indent=2)
            stream.write('\n')
    return passed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', required=True, help='fresh direct child of artifacts/controlled-pitch-acceptance (lowercase slug)')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--prepare', action='store_true', help='write fixtures and a NOT RUN manifest only; requires preflight')
    modes.add_argument('--run', action='store_true', help='reserved full native matrix; fails closed with exit 3')
    modes.add_argument('--startup-only', action='store_true', help='refuse unsafe host inputs before runtime; launch isolated read-only P1, verify via official SDK, close owned processes; no editing')
    args = parser.parse_args(argv)
    try:
        root = checked_root(args.root)
        hashes = prerequisites()
        display = startup_preflight() if args.startup_only else None
    except (ValueError, OSError) as exc:
        # Do not print exception paths or arbitrary environment/config contents.
        # Validation errors above are fixed safe diagnostics; OS errors are not.
        message = str(exc) if isinstance(exc, ValueError) else 'preflight filesystem check failed'
        print('REFUSED: ' + message, file=sys.stderr)
        return 2
    if args.startup_only:
        try:
            passed = startup_only(root, hashes, display)
        except ValueError:
            print('REFUSED: ' + HOST_INPUT_REFUSAL, file=sys.stderr)
            return 2
        except OSError:
            print('P1 STARTUP FAIL: preparation/report write failed; preserve owned root.', file=sys.stderr)
            return 1
        if passed:
            print('P1 STARTUP PASS: read-only native startup and cleanup completed.')
        else:
            print('P1 STARTUP FAIL: see owned startup.json; no editing attempted.', file=sys.stderr)
        print(NOT_RUN)
        return 0 if passed else 1
    if args.run:
        print(RUNTIME_PENDING)
        return 3
    if args.prepare:
        try:
            prepare(root, hashes)
        except OSError:
            print('REFUSED: preparation write failed; preserve partial root for inspection', file=sys.stderr)
            return 2
        print('PREPARED: disposable fixtures and preparation.json only.')
    else:
        print('PREFLIGHT OK: no files created and no processes launched.')
    print(NOT_RUN)
    return 3


if __name__ == '__main__':
    raise SystemExit(main())
