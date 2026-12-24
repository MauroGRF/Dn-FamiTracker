"""Setup checks: fake agent programs in a throwaway home, never the installed ones."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SETUP = Path(__file__).resolve().parents[1] / 'tools/dnft_setup.py'
sys.path.insert(0, str(SETUP.parent))

# Keeps its servers the way the real program does: refuses duplicates, writes its own file.
FAKE = '''import json, sys
from pathlib import Path
args = sys.argv[1:]
with open({log!r}, 'a') as log:
    log.write(json.dumps([{name!r}, *args]) + '\\n')
if {broken!r} and args[:2] == ['mcp', 'add']:
    print('login expired')
    sys.exit(1)
path = Path({settings!r})
data = json.loads(path.read_text()) if path.exists() else {{}}
servers = data.setdefault('mcp', {{}})
if args[:2] == ['mcp', 'remove']:
    if servers.pop(args[-1], None) is None:
        sys.exit(1)
else:
    split = args.index('--')
    if args[split - 1] in servers and {strict!r}:
        print('already exists')
        sys.exit(1)
    servers[args[split - 1]] = args[split + 1:]
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps(data))
'''
SETTINGS = {'claude': '.claude.json', 'codex': '.codex/config.toml', 'opencode': '.config/opencode/opencode.json',
            'agy': '.gemini/config/mcp_config.json'}


class SetupTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.home = Path(scratch.name).resolve() / 'my home'
        self.bin = self.home / 'bin'
        self.bin.mkdir(parents=True)
        self.log = self.home / 'calls'

    def install(self, name, broken=False):
        script = self.bin / f'{name}.py'
        script.write_text(FAKE.format(log=str(self.log), name=name, broken=broken, strict=name == 'claude',
                                      settings=str(self.home / SETTINGS[name])))
        if os.name == 'nt':  # How npm installs them.
            (self.bin / f'{name}.cmd').write_text(f'@"{sys.executable}" "%~dp0{name}.py" %*\n')
        else:
            (self.bin / name).write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')
            (self.bin / name).chmod(0o755)

    def run_setup(self, *arguments, answers='', setup=SETUP):
        keep = {key: value for key, value in os.environ.items() if key.upper() in ('SYSTEMROOT', 'PATHEXT', 'COMSPEC')}
        env = {**keep, 'PATH': str(self.bin), 'HOME': str(self.home), 'USERPROFILE': str(self.home),
               'LOCALAPPDATA': str(self.home)}
        # The Linux key lives in the project; only its creation is replaced.
        code = ('import runpy, sys, dnft_bridge_config as c\n'
                'if sys.platform != "win32": c.load_config = lambda **k: None\n'
                'sys.argv = sys.argv[1:]; sys.path.insert(0, sys.argv[0].rsplit("dnft_setup", 1)[0])\n'
                'runpy.run_path(sys.argv[0], run_name="__main__")')
        return subprocess.run([sys.executable, '-c', code, str(setup), *arguments], input=answers, text=True,
                              capture_output=True, cwd=SETUP.parent, env=env, timeout=120)

    def servers(self, name):
        return json.loads((self.home / SETTINGS[name]).read_text())['mcp']

    def copies(self, name):
        path = self.home / SETTINGS[name]
        return list(path.parent.glob(path.name + '.before-*'))

    def test_connects_every_agent_and_copies_previous_settings(self):
        for name in SETTINGS:
            self.install(name)
        original = json.dumps({'theme': 'dark', 'mcp': {'other': ['x']}})
        (self.home / '.claude.json').write_text(original)
        done = self.run_setup('--yes')
        self.assertEqual((done.returncode, done.stderr), (0, ''), done.stdout)
        for name in SETTINGS:
            command = self.servers(name)['dn-famitracker']
            self.assertEqual(command[:3], [sys.executable, str(SETUP.with_name('dnft_mcp.py')), '--config'])
        self.assertEqual(self.servers('claude')['other'], ['x'])
        self.assertEqual([copy.read_text() for copy in self.copies('claude')], [original])
        self.assertNotIn('token', done.stdout.lower())

    def test_running_again_replaces_an_entry_from_an_older_folder(self):
        self.install('claude')
        (self.home / '.claude.json').write_text(json.dumps({'mcp': {'dn-famitracker': ['old']}}))
        self.assertEqual(self.run_setup('--yes').returncode, 0)
        self.assertEqual(self.servers('claude')['dn-famitracker'][0], sys.executable)

    def test_asks_for_each_agent(self):
        self.install('claude')
        self.install('codex')
        done = self.run_setup(answers='n\nwhat\ny\n')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse((self.home / '.claude.json').exists())
        self.assertIn('dn-famitracker', self.servers('codex'))
        self.assertIn('Not found on this computer: OpenCode, Antigravity', done.stdout)

    def test_no_answer_changes_nothing(self):
        self.install('claude')
        self.assertEqual(self.run_setup().returncode, 0)
        self.assertFalse(self.log.exists())

    def test_failure_is_reported_and_the_others_continue(self):
        self.install('claude', broken=True)
        self.install('codex')
        done = self.run_setup('--yes')
        self.assertEqual(done.returncode, 1)
        self.assertIn('Claude Code: could not be connected\n    login expired', done.stdout)
        self.assertIn('Codex: done', done.stdout)

    def test_remove_disconnects_and_keeps_everything_else(self):
        for name in SETTINGS:
            self.install(name)
            path = self.home / SETTINGS[name]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({'keep': 'ñ', 'mcp': {'dn-famitracker': ['x'], 'other': ['y']}}))
        done = self.run_setup('--remove', '--yes')
        self.assertEqual((done.returncode, done.stderr), (0, ''), done.stdout)
        for name in SETTINGS:
            self.assertEqual(json.loads((self.home / SETTINGS[name]).read_text('utf-8')),
                             {'keep': 'ñ', 'mcp': {'other': ['y']}})
            self.assertEqual(len(self.copies(name)), 1)

    def test_remove_keeps_a_linked_settings_file_linked(self):
        self.install('opencode')
        path, target = self.home / SETTINGS['opencode'], self.home / 'dotfiles.json'
        path.parent.mkdir(parents=True)
        target.write_text(json.dumps({'mcp': {'dn-famitracker': ['x']}}))
        try:
            path.symlink_to(target)
        except OSError:
            self.skipTest('Windows needs a permission to create links')
        self.assertEqual(self.run_setup('--remove', '--yes').returncode, 0)
        self.assertTrue(path.is_symlink())
        self.assertEqual(json.loads(target.read_text()), {'mcp': {}})

    def test_failed_reconnection_keeps_the_working_entry(self):
        self.install('codex', broken=True)
        path = self.home / SETTINGS['codex']
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({'mcp': {'dn-famitracker': ['old']}}))
        self.assertEqual(self.run_setup('--yes').returncode, 1)
        self.assertEqual(self.servers('codex'), {'dn-famitracker': ['old']})

    @unittest.skipIf(os.name == 'nt', 'POSIX permissions')
    def test_settings_that_cannot_be_copied_do_not_stop_the_others(self):
        self.install('claude')
        self.install('codex')
        folder = self.home / '.codex'
        folder.mkdir()
        (folder / 'config.toml').write_text('{}')
        folder.chmod(0o500)
        self.addCleanup(folder.chmod, 0o700)
        self.install('opencode')
        done = self.run_setup('--yes')
        self.assertEqual((done.returncode, done.stderr), (1, ''))
        self.assertIn('Codex: its settings could not be copied', done.stdout)
        self.assertIn('OpenCode: done', done.stdout)

    def test_remove_leaves_commented_settings_for_the_person(self):
        self.install('opencode')
        path = self.home / '.config/opencode/opencode.jsonc'
        path.parent.mkdir(parents=True)
        text = '{ // mine\n "mcp": {"servers": {"dn-famitracker": {}}}}'
        path.write_text(text)
        done = self.run_setup('--remove', '--yes')
        self.assertEqual(done.returncode, 1)
        self.assertIn('by hand', done.stdout)
        self.assertEqual(path.read_text(), text)

    def test_agent_list_is_strict(self):
        self.install('codex')
        self.assertEqual(self.run_setup('--agents', 'pi').returncode, 2)
        done = self.run_setup('--agents', 'claude')
        self.assertEqual((done.returncode, done.stderr), (1, 'Not installed: claude\n'))
        self.assertFalse(self.log.exists())


if __name__ == '__main__':
    unittest.main()
