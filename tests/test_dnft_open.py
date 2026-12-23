"""dnft_open checks: a fake `wine` on PATH and a fake build, never the real tracker."""
import json
import os
from pathlib import Path
import signal
import socket
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest import mock

import test_dnft_mcp as base

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
sys.path.insert(0, str(TOOLS))
import dnft_open

FAKE_WINE = '''#!{python}
import json, os, sys, time
from pathlib import Path
here = Path(__file__).parent
names = [k for k in os.environ if k.upper().startswith('DNFT_')]
temp = here / 'launch.tmp'
temp.write_text(json.dumps(dict(argv=sys.argv[1:], env={{k: os.environ[k] for k in names}}, pid=os.getpid())))
temp.rename(here / 'launch.json')
if (here / 'crash').exists():
    sys.exit(3)
time.sleep(60)
'''


class OpenTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        wine = self.root / 'wine'
        wine.write_text(FAKE_WINE.format(python=sys.executable))
        wine.chmod(0o755)
        self.exe = self.root / 'Fake-Tracker.exe'
        self.exe.write_bytes(b'')
        self.modules = self.root / 'my songs'
        (self.modules / 'demo').mkdir(parents=True)
        self.module = self.modules / 'demo' / 'song one.ftm'
        self.module.write_bytes(b'')
        with socket.socket() as reserve:
            reserve.bind(('127.0.0.1', 0))
            self.config = {'port': reserve.getsockname()[1], 'token': 'ab' * 32}
        environment = {
            'PATH': f"{self.root}{os.pathsep}{os.environ['PATH']}", 'DISPLAY': ':99',
            'DNFT_MODULES_DIR': str(self.modules), 'DNFT_MEDIA_ROOT': str(self.root / 'media'),
            'DNFT_BRIDGE_ALLOW_WRITE': '1', 'dnft_bridge_allow_write': '1',
        }
        launch = mock.patch.object(dnft_open.dnft_agent_panel, 'launch')
        self.panel = launch.start()
        self.addCleanup(launch.stop)
        for patch in (mock.patch.dict(os.environ, environment),
                      mock.patch.object(dnft_open, 'EXE', self.exe),
                      mock.patch.object(dnft_open, 'TRACKER_NAME', 'fake-tracker.exe')):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(self.stop)

    def stop(self):
        for child in dnft_open._CHILDREN:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
            child.wait()
        dnft_open._CHILDREN.clear()

    def launched(self):
        path = self.root / 'launch.json'
        for _ in range(100):
            if path.exists():
                return json.loads(path.read_text())
            time.sleep(0.05)
        self.fail('fake wine never ran')

    def assert_not_launched(self):
        self.assertEqual(dnft_open._CHILDREN, [])
        self.assertFalse((self.root / 'launch.json').exists())

    def test_opens_fixed_build_read_only_even_with_inherited_write_opt_in(self):
        reply = dnft_open.start(self.config)
        self.assertEqual(reply, {'state': 'starting', 'write_enabled': False, 'module': None})
        launch = self.launched()
        self.assertEqual(launch['argv'], [str(self.exe)])
        self.assertEqual(launch['env'], {
            'DNFT_BRIDGE_PORT': str(self.config['port']), 'DNFT_BRIDGE_TOKEN': self.config['token'],
            'DNFT_AGENT_MEDIA_DIR': 'Z:' + str(self.root / 'media').replace('/', '\\'),
            'DNFT_MEDIA_ROOT': str(self.root / 'media'), 'DNFT_MODULES_DIR': str(self.modules)})

    def test_opens_module_inside_the_authorized_folder(self):
        reply = dnft_open.start(self.config, 'demo/song one.ftm')
        self.assertEqual(reply, {'state': 'starting', 'write_enabled': False, 'module': 'demo/song one.ftm'})
        self.assertEqual(self.launched()['argv'],
                         [str(self.exe), 'Z:' + str(self.module).replace('/', '\\')])

    def test_second_open_reports_running_tracker_and_launches_nothing(self):
        dnft_open.start(self.config)
        first = self.launched()['pid']
        reply = dnft_open.start(self.config, 'demo/song one.ftm')
        self.assertEqual(reply, {'state': 'already_running', 'module': None})
        self.assertEqual([child.pid for child in dnft_open._CHILDREN], [first])
        self.panel.assert_called_once_with()

    def test_simultaneous_opens_launch_one_tracker(self):
        running = dnft_open._process_running

        def slow_check():
            found = running()
            time.sleep(0.1)  # Widen the gap the lock must protect.
            return found

        with mock.patch.object(dnft_open, '_process_running', slow_check), ThreadPoolExecutor(4) as pool:
            states = [reply['state'] for reply in pool.map(lambda _: dnft_open.start(self.config), range(4))]
        self.assertEqual(sorted(states), ['already_running'] * 3 + ['starting'])
        self.assertEqual(len(dnft_open._CHILDREN), 1)

    def test_busy_bridge_port_counts_as_running(self):
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', self.config['port']))
            listener.listen()
            self.assertEqual(dnft_open.start(self.config), {'state': 'already_running', 'module': None})
        self.assert_not_launched()

    def test_rejects_modules_outside_the_folder_or_of_other_types(self):
        outside = self.root / 'outside.ftm'
        outside.write_bytes(b'')
        (self.modules / 'link.ftm').symlink_to(outside)
        (self.modules / 'notes.txt').write_text('x')
        (self.modules / 'folder.ftm').mkdir()
        for value in ('../outside.ftm', str(outside), 'link.ftm', 'notes.txt', 'folder.ftm', 'missing.ftm',
                      '', 'demo\\song one.ftm', 'demo/song\none.ftm', 'a' * 300 + '.ftm', 7, True, ['x.ftm']):
            with self.subTest(module=value), self.assertRaises((ValueError, FileNotFoundError)):
                dnft_open.start(self.config, value)
        self.assert_not_launched()

    def test_missing_build_desktop_or_wine_is_reported(self):
        with mock.patch.object(dnft_open, 'EXE', self.root / 'absent.exe'), \
                self.assertRaisesRegex(FileNotFoundError, 'tracker build'):
            dnft_open.start(self.config)
        with mock.patch.dict(os.environ, {'DISPLAY': '', 'WAYLAND_DISPLAY': ''}), \
                self.assertRaisesRegex(RuntimeError, 'desktop session'):
            dnft_open.start(self.config)
        with mock.patch.dict(os.environ, {'PATH': str(self.modules)}), \
                self.assertRaisesRegex(RuntimeError, 'Wine'):
            dnft_open.start(self.config)
        self.assert_not_launched()

    def test_immediate_exit_is_an_error(self):
        (self.root / 'crash').touch()
        with mock.patch.object(dnft_open, 'STARTUP_CHECK', 10), \
                self.assertRaisesRegex(RuntimeError, 'exit code 3'):
            dnft_open.start(self.config)


@unittest.skipIf(base.ClientSession is None, 'Official MCP SDK required')
class OpenMCPTests(unittest.IsolatedAsyncioTestCase):
    session = base.MCPTests.session

    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)

    async def test_discovery_and_strict_arguments(self):
        async with self.session(43210) as client:
            tool = {t.name: t for t in (await client.list_tools()).tools}['dnft_open']
            self.assertFalse(tool.annotations.read_only_hint)
            self.assertFalse(tool.annotations.destructive_hint)
            self.assertEqual(set(tool.input_schema['properties']), {'module'})
            self.assertFalse(tool.input_schema.get('required'))
            for arguments in ({'allow_write': True}, {'exe': '/bin/sh'}, {'module': 7}, {'module': '../x.ftm'}):
                with self.subTest(arguments=arguments):
                    result = await client.call_tool('dnft_open', arguments)
                    self.assertTrue(result.is_error)
                    self.assertIn('nothing opened', result.content[0].text)
                    self.assertIn('relative' if arguments == {'module': '../x.ftm'} else 'only an optional module',
                                  result.content[0].text)


if __name__ == '__main__':
    unittest.main()
