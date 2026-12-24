"""Public launcher checks: fake credentials and intercepted exec, never Wine."""
import configparser
import contextlib
import copy
import io
import os
from pathlib import Path
import runpy
import shlex
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
sys.path.insert(0, str(TOOLS))
import dnft_agent_panel
import dnft_bridge_config

SCRIPT = TOOLS / 'open_tracker_readonly.py'


class OpenTrackerTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.media = Path(scratch.name).resolve() / 'agent media'

    def run_launcher(self, args):
        config = {'port': 43210, 'token': 'ab' * 32}
        original_config = copy.deepcopy(config)
        inherited = {
            'HOME': '/desktop/home', 'XDG_RUNTIME_DIR': '/desktop/runtime',
            'WINEPREFIX': '/desktop/prefix', 'PULSE_SERVER': 'unix:/desktop/pulse',
            'DISPLAY': ':42', 'OTHER': 'preserved',
            'DNFT_MEDIA_ROOT': str(self.media), 'DNFT_AGENT_MEDIA_DIR': 'C:\\stale',
            'dnft_agent_media_dir': 'C:\\stale-too',
            'DNFT_BRIDGE_PORT': '1234', 'dnft_bridge_port': '2345',
            'DNFT_BRIDGE_TOKEN': 'stale', 'dnft_bridge_token': 'also-stale',
            'DNFT_BRIDGE_ALLOW_WRITE': '0' if args else '1',
            'dnft_bridge_allow_write': '1', 'DnFt_BrIdGe_AlLoW_WrItE': '1',
        }
        stdout, stderr = io.StringIO(), io.StringIO()
        code = 0
        with mock.patch.dict(os.environ, inherited, clear=True), \
                mock.patch.object(sys, 'argv', [SCRIPT.name, *args]), \
                mock.patch.object(dnft_bridge_config, 'load_config', return_value=config) as load, \
                mock.patch('os.execvpe') as execute, \
                mock.patch.object(dnft_agent_panel, 'launch') as self.panel, \
                contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                runpy.run_path(str(SCRIPT), run_name='__main__')
            except SystemExit as error:
                code = error.code
            self.assertEqual(dict(os.environ), inherited)
        self.assertEqual(config, original_config)
        return code, stdout.getvalue(), stderr.getvalue(), load, execute, inherited, config

    def assert_launch(self, args, allow_write):
        code, stdout, stderr, load, execute, inherited, config = self.run_launcher(args)
        self.assertEqual((code, stdout, stderr), (0, '', ''))
        load.assert_called_once_with(TOOLS.parent / '.dnft-private/bridge.json', create=False)
        expected = dnft_bridge_config.bridge_environment(config, {
            key: value for key, value in inherited.items()
            if key.upper() not in {'DNFT_BRIDGE_PORT', 'DNFT_BRIDGE_TOKEN',
                                   'DNFT_BRIDGE_ALLOW_WRITE', 'DNFT_AGENT_MEDIA_DIR'}
        })
        # Renders need the fixed media root in both modes; stale values never leak.
        expected['DNFT_AGENT_MEDIA_DIR'] = 'Z:' + str(self.media).replace('/', '\\')
        self.assertTrue(self.media.is_dir())
        if allow_write:
            expected['DNFT_BRIDGE_ALLOW_WRITE'] = '1'
        execute.assert_called_once_with(
            'wine', ['wine', str(TOOLS.parent /
                               'artifacts/agent-panel-build/591ee40d/candidate/app/Dn-FamiTracker.exe')],
            expected)
        self.panel.assert_called_once_with()

    def test_default_preserves_desktop_and_removes_inherited_bridge_settings(self):
        self.assert_launch([], allow_write=False)

    def test_allow_write_is_exact_child_only_opt_in(self):
        self.assert_launch(['--allow-write'], allow_write=True)

    def test_abbreviated_write_flags_are_rejected_before_effects(self):
        for flag in ('--allow', '--allow-w'):
            with self.subTest(flag=flag):
                code, stdout, stderr, load, execute, _, _ = self.run_launcher([flag])
                self.assertEqual((code, stdout), (2, ''))
                self.assertEqual(
                    stderr,
                    'usage: open_tracker_readonly.py [-h] [--allow-write]\n'
                    f'open_tracker_readonly.py: error: unrecognized arguments: {flag}\n',
                )
                load.assert_not_called()
                execute.assert_not_called()
                self.panel.assert_not_called()

    def test_help_has_no_credential_or_launch_effects(self):
        code, stdout, stderr, load, execute, _, _ = self.run_launcher(['--help'])
        self.assertEqual(code, 0)
        self.assertEqual(stderr, '')
        self.assertIn('agent-panel candidate 591ee40d', stdout)
        self.assertIn('--allow-write', stdout)
        self.assertIn('read-only by default', stdout)
        self.assertIn('child native environment only', stdout)
        load.assert_not_called()
        execute.assert_not_called()
        self.panel.assert_not_called()

    def test_desktop_entries_have_separate_explicit_permissions(self):
        root = '/desktop/project with spaces/Dn-FamiTracker'
        python = '/usr/bin/python3'
        for name, args, label in (
                ('dnft-mcp-readonly.desktop.in', [], 'Read-only'),
                ('dnft-mcp-edit.desktop.in', ['--allow-write'], 'Editing enabled')):
            with self.subTest(entry=name):
                template = (TOOLS / 'desktop' / name).read_text()
                rendered = template.replace('@PROJECT_ROOT@', root).replace('@PYTHON@', python)
                self.assertNotIn('@PROJECT_ROOT@', rendered)
                self.assertNotIn('@PYTHON@', rendered)
                entry = configparser.ConfigParser(interpolation=None)
                entry.read_string(rendered)
                self.assertEqual(entry.sections(), ['Desktop Entry'])
                desktop = entry['Desktop Entry']
                self.assertEqual(desktop['Type'], 'Application')
                self.assertIn(label, desktop['Name'])
                self.assertEqual(desktop['Path'], root)
                self.assertFalse(desktop.getboolean('Terminal'))
                self.assertEqual(shlex.split(desktop['Exec']),
                                 [python, root + '/tools/open_tracker_readonly.py', *args])
                self.assertNotIn('DNFT_BRIDGE_', rendered)
                # Follow the public entry argv through the intercepted launcher:
                # assert exact exit/stdout/stderr, config reuse and child environment.
                self.assert_launch(args, allow_write=bool(args))

    def test_invalid_argument_rejected_before_effects(self):
        code, stdout, stderr, load, execute, _, _ = self.run_launcher(['--unknown'])
        self.assertEqual((code, stdout), (2, ''))
        self.assertEqual(stderr,
                         'usage: open_tracker_readonly.py [-h] [--allow-write]\n'
                         'open_tracker_readonly.py: error: unrecognized arguments: --unknown\n')
        load.assert_not_called()
        execute.assert_not_called()
        self.panel.assert_not_called()


if __name__ == '__main__':
    unittest.main()
