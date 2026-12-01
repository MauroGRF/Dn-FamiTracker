"""Preparation contract only: no Wine, GUI, network, or native execution."""
import contextlib
import asyncio
import copy
import importlib.util
import io
import hashlib
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / 'tools/native_pitch_acceptance.py'
spec = importlib.util.spec_from_file_location('acceptance', SOURCE)
acceptance = importlib.util.module_from_spec(spec)
spec.loader.exec_module(acceptance)


class SafetyTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(prefix='dnft-preparation-test-')
        self.addCleanup(self.scratch.cleanup)
        self.repo = Path(self.scratch.name)
        self.base = self.repo / 'artifacts/controlled-pitch-acceptance'
        self.base.mkdir(parents=True)
        self.addCleanup(patch.stopall)
        patch.object(acceptance, 'REPO', self.repo).start()
        patch.object(acceptance, 'BASE', self.base).start()
        self.candidate = self.repo / 'candidate.exe'
        self.candidate.write_bytes(b'controlled test binary, never executed')
        patch.object(acceptance, 'CANDIDATE', self.candidate).start()
        patch.object(acceptance, 'CANDIDATE_SHA256', hashlib.sha256(self.candidate.read_bytes()).hexdigest()).start()
        self.controller = self.base / 'controller.exe'
        self.controller.write_bytes(b'controlled test controller, never executed')
        patch.object(acceptance, 'CONTROLLER', self.controller).start()
        patch.object(acceptance, 'CONTROLLER_SHA256', hashlib.sha256(self.controller.read_bytes()).hexdigest()).start()
        self.python = self.repo / 'python'
        self.python.write_bytes(b'controlled SDK interpreter placeholder, never executed')
        patch.object(acceptance, 'SDK_PYTHON', self.python).start()
        self.which = patch.object(acceptance.shutil, 'which', side_effect=lambda name: '/usr/bin/' + name).start()
        patch.object(acceptance.importlib.util, 'find_spec', return_value=object()).start()
        patch.object(acceptance.secrets, 'randbelow', return_value=321).start()
        patch.object(acceptance.os.path, 'lexists', return_value=False).start()
        self.popen = patch('subprocess.Popen', side_effect=AssertionError('process forbidden')).start()
        self.run = patch('subprocess.run', side_effect=AssertionError('process forbidden')).start()

    def invoke(self, *args):
        before = sorted(str(p.relative_to(self.repo)) for p in self.repo.rglob('*'))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = acceptance.main(list(args))
        self.popen.assert_not_called()
        self.run.assert_not_called()
        after = sorted(str(p.relative_to(self.repo)) for p in self.repo.rglob('*'))
        return code, out.getvalue(), err.getvalue(), before, after

    def assert_refused(self, root, message):
        code, out, err, before, after = self.invoke('--root', str(root))
        self.assertEqual((code, out, err), (2, '', 'REFUSED: ' + message + '\n'))
        self.assertEqual(before, after)

    def test_existing_root_unchanged(self):
        root = self.base / 'existing'
        root.mkdir()
        marker = root / 'sentinel'
        marker.write_bytes(b'unchanged')
        self.assert_refused(root, 'run root already exists or is a symlink')
        self.assertEqual(marker.read_bytes(), b'unchanged')

    def test_dangling_symlink_root_refused(self):
        root = self.base / 'dangling'
        root.symlink_to(self.repo / 'absent')
        self.assert_refused(root, 'run root already exists or is a symlink')
        self.assertTrue(root.is_symlink())

    def test_arbitrary_root_refused(self):
        self.assert_refused(self.repo / 'arbitrary',
                            'run root must be a fresh direct child of artifacts/controlled-pitch-acceptance')

    def test_startup_only_refuses_existing_root_before_runtime(self):
        root = self.base / 'existing'
        root.mkdir()
        with patch.object(acceptance, 'startup_only', create=True) as runtime:
            code, out, err, before, after = self.invoke('--startup-only', '--root', str(root))
        self.assertEqual((code, out, err), (2, '', 'REFUSED: run root already exists or is a symlink\n'))
        self.assertEqual(before, after)
        runtime.assert_not_called()

    def test_startup_only_dispatch_and_truthful_partial_verdict(self):
        root = self.base / 'fresh'
        with patch.object(acceptance, 'startup_only', return_value=True, create=True) as runtime:
            code, out, err, before, after = self.invoke('--startup-only', '--root', str(root))
        runtime.assert_called_once()
        self.assertEqual(runtime.call_args.args[0], root)
        self.assertEqual((code, out, err), (0,
            'P1 STARTUP PASS: read-only native startup and cleanup completed.\n' + acceptance.NOT_RUN + '\n', ''))
        self.assertEqual(before, after)

    def test_startup_rejects_controller_hash_mismatch_before_effects(self):
        root = self.base / 'fresh'
        authorized = hashlib.sha256(self.controller.read_bytes()).hexdigest()
        with patch.object(acceptance, 'CONTROLLER_SHA256', authorized), \
             patch.object(acceptance, 'startup_only') as runtime:
            self.controller.write_bytes(b'replaced controller, never executed')
            code, out, err, before, after = self.invoke('--startup-only', '--root', str(root))
        self.assertEqual((code, out, err), (2, '',
            'REFUSED: verified controller unavailable or hash mismatch\n'))
        self.assertEqual(before, after)
        self.assertFalse(root.exists())
        self.assertEqual(self.controller.read_bytes(), b'replaced controller, never executed')
        runtime.assert_not_called()

    def test_startup_display_collision_no_effects(self):
        root = self.base / 'fresh'
        with patch.object(acceptance.secrets, 'randbelow', return_value=321), \
             patch.object(acceptance.os.path, 'lexists', return_value=True), \
             patch.object(acceptance, 'startup_only') as runtime:
            code, out, err, before, after = self.invoke('--startup-only', '--root', str(root))
        self.assertEqual((code, out, err), (2, '',
            'REFUSED: isolated display collision; no processes or root created\n'))
        self.assertEqual(before, after)
        runtime.assert_not_called()

    def test_startup_rejects_bad_candidate_arbitrary_path_and_symlink_before_launch(self):
        root = self.base / 'fresh'
        with patch.object(acceptance, 'startup_only') as runtime:
            self.candidate.write_bytes(b'changed')
            code, out, err, before, after = self.invoke('--startup-only', '--root', str(root))
            self.assertEqual((code, out, err), (2, '',
                'REFUSED: verified tracker candidate unavailable or hash mismatch\n'))
            self.assertEqual(before, after)
            runtime.assert_not_called()
            for bad in (self.repo / 'arbitrary', self.base / 'symlink'):
                if bad.name == 'symlink':
                    bad.symlink_to(self.repo)
                code, out, err, before, after = self.invoke('--startup-only', '--root', str(bad))
                self.assertEqual(code, 2)
                self.assertEqual(out, '')
                self.assertTrue(err.startswith('REFUSED: '))
                self.assertEqual(before, after)
            runtime.assert_not_called()

    def test_startup_failure_exit_and_message(self):
        with patch.object(acceptance, 'startup_only', return_value=False):
            code, out, err, before, after = self.invoke('--startup-only', '--root', str(self.base / 'fresh'))
        self.assertEqual((code, out, err), (1, acceptance.NOT_RUN + '\n',
            'P1 STARTUP FAIL: see owned startup.json; no editing attempted.\n'))
        self.assertEqual(before, after)

    def test_existing_symlink_root_refused(self):
        root = self.base / 'linked'
        root.symlink_to(self.repo, target_is_directory=True)
        self.assert_refused(root, 'run root already exists or is a symlink')

    def test_symlink_parent_refused(self):
        linked = self.repo / 'linked-base'
        linked.symlink_to(self.base, target_is_directory=True)
        with patch.object(acceptance, 'BASE', linked):
            self.assert_refused(linked / 'fresh', 'symlink path components are forbidden')

    def test_traversal_and_non_slug_refused(self):
        for name in ('../outside', '.hidden', 'with space', 'UPPER', 'fresh/../other'):
            self.assert_refused(self.base / name,
                'run root must be a fresh direct child of artifacts/controlled-pitch-acceptance')

    def test_default_preflight_never_creates_root(self):
        code, out, err, before, after = self.invoke('--root', str(self.base / 'fresh'))
        self.assertEqual((code, out, err), (3,
            'PREFLIGHT OK: no files created and no processes launched.\n' + acceptance.NOT_RUN + '\n', ''))
        self.assertEqual(before, after)

    def test_reserved_run_fails_closed(self):
        code, out, err, before, after = self.invoke('--run', '--root', str(self.base / 'fresh'))
        self.assertEqual((code, out, err), (3, acceptance.RUNTIME_PENDING + '\n', ''))
        self.assertEqual(before, after)

    def test_unverified_binary_unchanged(self):
        self.candidate.write_bytes(b'unverified')
        self.assert_refused(self.base / 'fresh', 'verified tracker candidate unavailable or hash mismatch')
        self.assertEqual(self.candidate.read_bytes(), b'unverified')

    def test_candidate_symlink_refused(self):
        link = self.repo / 'candidate-link.exe'
        link.symlink_to(self.candidate)
        with patch.object(acceptance, 'CANDIDATE', link):
            self.assert_refused(self.base / 'fresh', 'symlink path components are forbidden')

    def test_controlled_missing_xvfb_no_effects(self):
        self.which.side_effect = lambda name: None if name == 'Xvfb' else '/usr/bin/' + name
        self.assert_refused(self.base / 'fresh', 'missing prerequisites: Xvfb')

    def test_controlled_missing_controller_no_effects(self):
        with patch.object(acceptance, 'CONTROLLER', self.base / 'absent.exe'):
            self.assert_refused(self.base / 'fresh', 'verified controller unavailable or hash mismatch')

    def test_controlled_missing_sdk_no_effects(self):
        with patch.object(acceptance.importlib.util, 'find_spec', return_value=None):
            self.assert_refused(self.base / 'fresh',
                'project MCP SDK interpreter unavailable; use artifacts/mcp-venv/bin/python')

    def test_argument_errors_no_effects(self):
        for args in ([], ['--root', str(self.base / 'fresh'), '--prepare', '--run'],
                     ['--root', str(self.base / 'fresh'), '--tracker', '/arbitrary.exe']):
            before = sorted(self.repo.rglob('*'))
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
                acceptance.main(args)
            self.assertEqual(caught.exception.code, 2)
            self.assertEqual(before, sorted(self.repo.rglob('*')))
            self.popen.assert_not_called()
            self.run.assert_not_called()

    def test_prepare_only_disposable_files_and_not_run_manifest(self):
        root = self.base / 'fresh'
        code, out, err, _, _ = self.invoke('--prepare', '--root', str(root))
        self.assertEqual((code, out, err), (3,
            'PREPARED: disposable fixtures and preparation.json only.\n' + acceptance.NOT_RUN + '\n', ''))
        self.assertEqual(sorted(p.name for p in root.iterdir()),
                         ['fixtureA.ftm', 'fixtureB.ftm', 'preparation.json'])
        self.assertEqual(root.stat().st_mode & 0o777, 0o700)
        data = json.loads((root / 'preparation.json').read_text())
        self.assertFalse(data['executed'])
        self.assertFalse(data['runtime_launch_enabled'])
        self.assertEqual(data['verdict'], 'NOT RUN')
        for name, metadata in data['fixtures'].items():
            self.assertEqual(hashlib.sha256((root / name).read_bytes()).hexdigest(), metadata['sha256'])
            self.assertFalse(metadata['native_loaded'])
        self.assertEqual([v['state'] for v in data['phases'][1:]],
            ['startup-only-implemented-not-run'] + ['not-implemented'] * 5)
        self.assert_refused(root, 'run root already exists or is a symlink')


class FixtureTests(unittest.TestCase):
    def decode(self, variant):
        raw = acceptance.fixture(variant)
        self.assertTrue(raw.startswith(b'FamiTracker Module' + struct.pack('<I', 0x0450)))
        offset = 22  # Literal 18-byte header + LE version, NOT a padded 256-byte header.
        blocks = {}
        while raw[offset:offset+3] != b'END':
            name = raw[offset:offset+16]
            self.assertEqual(len(name), 16)
            version, length = struct.unpack_from('<II', raw, offset+16)
            offset += 24
            payload = raw[offset:offset+length]
            self.assertEqual(len(payload), length)
            self.assertNotIn(name, blocks)
            blocks[name.rstrip(b'\0')] = (version, payload)
            offset += length
        self.assertEqual(raw[offset:], b'END')
        return blocks

    def test_unpadded_header_blocks_and_parameters(self):
        for variant in ('A', 'B'):
            blocks = self.decode(variant)
            self.assertEqual(list(blocks), [b'PARAMS', b'HEADER', b'FRAMES', b'PATTERNS'])
            self.assertEqual(blocks[b'PARAMS'], (6, b'\0' + struct.pack('<7i', 5, 0, 0, 1, 4, 16, 32)))
            header = blocks[b'HEADER']
            self.assertEqual(header, (3, b'\1' +
                f'Fixture {variant} one\0Fixture {variant} two\0'.encode('ascii') +
                b''.join(bytes((channel, 3, 3)) for channel in range(5))))

    def test_two_frames_share_pattern_zero_in_both_tracks(self):
        version, payload = self.decode('A')[b'FRAMES']
        self.assertEqual(version, 3)
        self.assertEqual(len(payload), 52)
        for offset in (0, 26):
            self.assertEqual(struct.unpack_from('<4i', payload, offset), (2, 6, 150, 16))
            self.assertEqual(payload[offset+16:offset+26], bytes(10))

    def test_all_cells_sentinels_four_effects_and_rejection_fixtures(self):
        fixtures = {}
        for variant in ('A', 'B'):
            version, payload = self.decode(variant)[b'PATTERNS']
            self.assertEqual(version, 4)
            offset, cells = 0, {}
            while offset < len(payload):
                track, channel, pattern, count = struct.unpack_from('<4i', payload, offset)
                offset += 16
                self.assertIn(track, (0, 1))
                self.assertIn(channel, range(5))
                self.assertEqual(pattern, 0)
                self.assertEqual(count, 4 if channel == 0 else 2)
                for _ in range(count):
                    row = struct.unpack_from('<i', payload, offset)[0]
                    cell = payload[offset+4:offset+16]
                    offset += 16
                    self.assertEqual(len(cell), 12)
                    self.assertEqual(cell[2:4], bytes((64, 10)))
                    self.assertEqual(cell[4:], bytes((1, 6, 2, 1, 3, 2, 4, 1)))
                    cells[track, channel, row] = cell
            self.assertEqual(offset, len(payload))
            self.assertEqual(len(cells), 24)
            for track in (0, 1):
                for channel in range(5):
                    pitch = 1 + track + channel + (5 if variant == 'B' else 0)
                    self.assertEqual(cells[track, channel, 0][:2], bytes((pitch, 3)))
                    self.assertEqual(cells[track, channel, 1][:2], bytes((pitch+1, 4)))
                self.assertEqual(cells[track, 0, 2][0], 13)  # RELEASE
                self.assertEqual(cells[track, 0, 3][0], 14)  # HALT
                self.assertNotIn((track, 0, 4), cells)  # implicit blank cell
            fixtures[variant] = cells
        self.assertNotEqual(fixtures['A'], fixtures['B'])
        self.assertNotEqual(acceptance.fixture('A'), acceptance.fixture('B'))
        self.assertEqual(acceptance.fixture('A'), acceptance.fixture('A'))

    def test_invalid_fixture_and_block_inputs(self):
        for variant in ('C', '', None):
            with self.assertRaises(ValueError):
                acceptance.fixture(variant)
        for name in ('', 'x'*16):
            with self.assertRaises(ValueError):
                acceptance.block(name, 1, b'')
        with self.assertRaises(ValueError):
            acceptance.block('PARAMS', 1, bytes(0x80001))


class FakeProcess:
    """Retained Linux handle surrogate; never launches an executable."""
    def __init__(self):
        self.pid = 24680
        self.stdin, self.stdout = io.BytesIO(), io.BytesIO()
        self.returncode = None
        self.terminated = self.killed = False

    def poll(self):
        return self.returncode

    def wait(self, timeout):
        if self.returncode is None:
            self.returncode = 0
        return self.returncode

    def terminate(self):
        self.terminated, self.returncode = True, -15

    def kill(self):
        self.killed, self.returncode = True, -9


def native_observation():
    raw = bytes((1, 3, 64, 10)).hex() + acceptance.FILE_EFFECTS.hex()
    return {
        'dnft_ping': dict(ok=True, protocol=1, reply='pong'),
        'dnft_status': dict(ok=True, protocol=1, loaded=True, modified=False,
            selected_track=0, track_count=2, channel_count=5, pattern_length=16, frame_count=2),
        'dnft_track_context': dict(track=0, track_count=2, channel_count=5, pattern_length=16, frame_count=2),
        'dnft_edit_context': dict(write_enabled=False, frames=[0, 1], expected_cell=raw,
                                 cell=dict(raw=raw), document_id='a'*32),
    }


class StartupLogicTests(unittest.TestCase):
    """Mocked runtime and SDK logic only; NOT native behavioral proof."""
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix='dnft-p1-logic-')
        self.addCleanup(scratch.cleanup)
        self.repo = Path(scratch.name)
        self.base = self.repo / 'artifacts/controlled-pitch-acceptance'
        self.base.mkdir(parents=True)
        self.root = self.base / 'startup'
        self.addCleanup(patch.stopall)
        patch.object(acceptance, 'REPO', self.repo).start()
        patch.object(acceptance, 'BASE', self.base).start()
        self.popen = patch.object(acceptance.subprocess, 'Popen', side_effect=AssertionError('native launch forbidden')).start()
        self.hashes = dict(candidate_sha256='candidate', controller_sha256='controller')

    def test_environment_is_constructed_not_inherited_and_no_write_enablement(self):
        private = dict(DISPLAY='user-display', XAUTHORITY='user-authority', HOME='user-home',
                       WINEPREFIX='user-prefix', DNFT_BRIDGE_ALLOW_WRITE='1', API_TOKEN='not-for-child')
        with patch.dict(acceptance.os.environ, private):
            env = acceptance.isolated_environment(self.root, 1234)
        self.assertNotIn('API_TOKEN', env)
        self.assertNotIn('DNFT_BRIDGE_ALLOW_WRITE', env)
        self.assertTrue({v for k, v in private.items() if k != 'DNFT_BRIDGE_ALLOW_WRITE'}.isdisjoint(env.values()))
        self.assertEqual(env['DISPLAY'], ':1234')
        self.assertEqual(env['WINEARCH'], 'win64')
        self.assertEqual(env['WINEDLLOVERRIDES'], 'mscoree,mshtml=')
        for field in ('HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'XDG_DATA_HOME',
                      'XDG_RUNTIME_DIR', 'TMPDIR', 'WINEPREFIX', 'XAUTHORITY'):
            self.assertTrue(Path(env[field]).is_relative_to(self.root))
        self.assertEqual({k: env[k] for k in ('USER', 'LOGNAME', 'SHELL', 'TERM')},
                         dict(USER='dnft-fixture', LOGNAME='dnft-fixture', SHELL='/bin/false', TERM='dumb'))
        self.popen.assert_not_called()

    def test_authority_binary_format_and_source_registry_keys(self):
        cookie = bytes(range(16))
        raw = acceptance.authority(1234, cookie)
        self.assertEqual(struct.unpack_from('>H', raw)[0], 65535)
        offset, fields = 2, []
        while offset < len(raw):
            length = struct.unpack_from('>H', raw, offset)[0]
            offset += 2
            fields.append(raw[offset:offset+length])
            offset += length
        self.assertEqual(fields, [b'', b'1234', b'MIT-MAGIC-COOKIE-1', cookie])
        registry = acceptance.startup_registry()
        self.assertIn('[HKEY_CURRENT_USER\\Software\\Dn-FamiTracker\\General]', registry)
        self.assertIn('"Check for new versions"=dword:00000000', registry)
        self.assertIn('"Single instance"=dword:00000000', registry)
        self.assertIn('"Volume"=dword:00000000', registry)
        self.assertIn('[HKEY_CURRENT_USER\\Software\\Wine\\Drivers]', registry)
        self.assertIn('"Audio"=""', registry)
        self.assertNotIn('HKEY_LOCAL_MACHINE', registry)

    def transaction(self, fail=None, forced=False):
        runtime = acceptance.Startup(self.root, 1234)
        plans = []
        def spawn(name, argv, env, protocol=False):
            if fail == name:
                raise RuntimeError('controlled ' + name)
            process = FakeProcess()
            plans.append((name, argv, env, process))
            runtime.resources.append((name, process))
            return process
        def protocol(name, maximum=15, cleanup=False):
            if name == 'closed':
                runtime.closed = True
                if forced:
                    raise RuntimeError('controlled forced close')
                runtime.controller.returncode = 0
            return dict(event=name)
        async def sdk_reads(env, path):
            if fail == 'sdk':
                raise RuntimeError('controlled SDK failure')
            acceptance.check_observation(native_observation())
            runtime.event('native_reads_verified', write_enabled=False, modified=False)
        runtime.spawn = spawn
        runtime.protocol = protocol
        runtime.display_ready = lambda process, cookie: None
        runtime.sdk_reads = sdk_reads
        return runtime, plans

    def test_complete_plan_private_auth_no_edits_and_owned_cleanup(self):
        runtime, plans = self.transaction()
        with patch.object(acceptance, 'Startup', return_value=runtime):
            passed = acceptance.startup_only(self.root, self.hashes, 1234)
        self.assertTrue(passed)
        self.assertEqual([p[0] for p in plans], ['xvfb', 'wine-bootstrap', 'controller'])
        xvfb = plans[0]
        self.assertIn('-auth', xvfb[1])
        self.assertNotIn('-ac', xvfb[1])
        self.assertEqual(xvfb[1][xvfb[1].index('-nolisten')+1], 'tcp')
        for _, _, env, _ in plans:
            self.assertNotIn('DNFT_BRIDGE_ALLOW_WRITE', env)
            self.assertEqual(env['WINEPREFIX'], str(self.root / 'wine-prefix'))
        self.assertNotIn('DNFT_BRIDGE_TOKEN', plans[0][2])
        self.assertNotIn('DNFT_BRIDGE_TOKEN', plans[1][2])
        self.assertIn('DNFT_BRIDGE_TOKEN', plans[2][2])
        self.assertEqual(plans[2][1][-2:], ['--startup-only', 'startup'])
        self.assertTrue(plans[0][3].terminated)
        self.assertFalse(plans[2][3].terminated)
        self.assertTrue(all(p[3].poll() is not None for p in plans))
        for name in ('private/bridge.json', 'private/Xauthority'):
            self.assertEqual((self.root / name).stat().st_mode & 0o777, 0o600)
        report = json.loads((self.root / 'startup.json').read_text())
        self.assertEqual((report['p1'], report['overall'], report['editing_attempted']), ('PASS', 'NOT RUN', False))
        text = (self.root / 'startup.json').read_text()
        config = json.loads((self.root / 'private/bridge.json').read_text())
        self.assertNotIn(config['token'], text)
        self.popen.assert_not_called()

    def test_each_launch_and_sdk_failure_preserves_evidence_and_cleans_owned_handles(self):
        for fail in ('xvfb', 'wine-bootstrap', 'controller', 'sdk'):
            self.root = self.base / fail
            runtime, plans = self.transaction(fail=fail)
            with patch.object(acceptance, 'Startup', return_value=runtime):
                self.assertFalse(acceptance.startup_only(self.root, self.hashes, 1234))
            report = json.loads((self.root / 'startup.json').read_text())
            self.assertEqual(report['p1'], 'FAIL')
            self.assertIn('startup_failed', [e['event'] for e in report['events']])
            self.assertTrue(all(p[3].poll() is not None for p in plans))
        self.popen.assert_not_called()

    def test_forced_tracker_close_is_failure_not_pass(self):
        runtime, plans = self.transaction(forced=True)
        with patch.object(acceptance, 'Startup', return_value=runtime):
            self.assertFalse(acceptance.startup_only(self.root, self.hashes, 1234))
        self.assertEqual(json.loads((self.root / 'startup.json').read_text())['p1'], 'FAIL')
        self.assertTrue(plans[-1][3].terminated)

    def test_document_gate_fixture_failures_are_not_mocked_into_success(self):
        good = native_observation()
        acceptance.check_observation(good)
        for tool, field, value in (('dnft_status', 'modified', True),
                ('dnft_status', 'loaded', False), ('dnft_status', 'track_count', 1),
                ('dnft_edit_context', 'write_enabled', True),
                ('dnft_edit_context', 'frames', [0]),
                ('dnft_edit_context', 'expected_cell', '00'*12)):
            bad = copy.deepcopy(good)
            bad[tool][field] = value
            with self.assertRaises(ValueError):
                acceptance.check_observation(bad)

    def test_deadline_and_diagnostic_redaction(self):
        runtime = acceptance.Startup(self.root, 1234)
        runtime.end = acceptance.time.monotonic() - 1
        with self.assertRaises(TimeoutError):
            runtime.budget(1)
        runtime.secrets = ['fixture-token', 'fixture-cookie']
        thread = SimpleNamespace(join=lambda timeout: None, is_alive=lambda: False)
        runtime.captures = [('fake-stderr', SimpleNamespace(data=b'fixture-token fixture-cookie error',
                                                           truncated=False, thread=thread))]
        self.assertTrue(runtime.cleanup())
        text = json.dumps(runtime.events)
        self.assertNotIn('fixture-token', text)
        self.assertNotIn('fixture-cookie', text)
        self.assertIn('[REDACTED]', text)

    def test_controller_protocol_ready_unknown_modal_and_forced_close(self):
        for payload, wanted, error in (
            (b'{"event":"started","windows_pid":123}\n{"event":"ready","ok":true}\n', 'ready', None),
            (b'{"event":"unknown_owned_modal","ok":false}\n', 'ready', RuntimeError),
            (b'{"event":"closed","forced":true}\n', 'closed', RuntimeError),
            (b'{"event":"ready","ok":false}\n', 'ready', RuntimeError),
            (b'', 'ready', RuntimeError)):
            read_fd, write_fd = acceptance.os.pipe()
            with acceptance.os.fdopen(write_fd, 'wb') as writer:
                writer.write(payload)
            with acceptance.os.fdopen(read_fd, 'rb', buffering=0) as reader:
                runtime = acceptance.Startup(self.root, 1234)
                runtime.controller = SimpleNamespace(stdout=reader)
                if error:
                    with self.assertRaises(error):
                        runtime.protocol(wanted, 1)
                else:
                    self.assertEqual(runtime.protocol(wanted, 1)['event'], wanted)
                self.assertNotIn('windows_pid', json.dumps(runtime.events))

    def test_display_rejects_bad_authentication_without_retry(self):
        runtime = acceptance.Startup(self.root, 1234)
        client = unittest.mock.MagicMock()
        client.__enter__.return_value = client
        client.recv.return_value = b'\0'
        with patch.object(acceptance.os.path, 'exists', return_value=True), \
             patch.object(acceptance.socket, 'socket', return_value=client):
            with self.assertRaises(RuntimeError):
                runtime.display_ready(FakeProcess(), b'private-cookie-16')
        client.connect.assert_called_once_with('/tmp/.X11-unix/X1234')
        client.sendall.assert_called_once()
        self.assertNotIn('private-cookie', json.dumps(runtime.events))

    def test_diagnostics_drop_config_and_environment_records(self):
        text = acceptance.sanitize_diagnostics(
            b'normal error\n{"port":1234,"token":"fixture-secret"}\nHOME=private\n', ['fixture-secret'])
        self.assertIn('normal error', text)
        self.assertNotIn('fixture-secret', text)
        self.assertNotIn('"port"', text)
        self.assertNotIn('private', text)
        self.assertEqual(text.count('[REDACTED CONFIG/ENVIRONMENT RECORD]'), 2)

    def test_official_sdk_read_call_list_and_no_write_tool(self):
        import mcp
        import mcp.client.stdio as stdio
        results = native_observation()
        calls, plans = [], []
        class Client:
            async def __aenter__(self): return self
            async def __aexit__(self, *args): return False
            async def initialize(self): pass
            async def call_tool(self, name, args):
                calls.append((name, args))
                return SimpleNamespace(is_error=False, structured_content=results[name])
        @contextlib.asynccontextmanager
        async def transport(params, errlog):
            plans.append(params)
            yield object(), object()
        runtime = acceptance.Startup(self.root, 1234)
        env = acceptance.isolated_environment(self.root, 1234)
        with patch.object(mcp, 'ClientSession', return_value=Client()), patch.object(stdio, 'stdio_client', transport):
            asyncio.run(runtime.sdk_reads(env, self.root / 'private/bridge.json'))
        self.assertEqual([name for name, _ in calls],
            ['dnft_ping', 'dnft_status', 'dnft_track_context', 'dnft_edit_context'])
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0].command, str(acceptance.SDK_PYTHON))
        self.assertNotIn('DNFT_BRIDGE_ALLOW_WRITE', plans[0].env)
        self.assertTrue(runtime.cleanup())
        self.popen.assert_not_called()


if __name__ == '__main__':
    unittest.main()
