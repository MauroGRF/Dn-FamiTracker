"""Panel helper against the real bridge and session, with a fake `claude`; no model is called."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import unittest
from unittest import mock

import test_native_panel as native

sys.path.insert(0, str(native.ROOT / 'tools'))
import dnft_agent_panel as panel

FAKE = '''#!{python}
import json, os, sys, time
from pathlib import Path
here = Path(__file__).parent
prompt = sys.stdin.read()
with open(here / 'calls.jsonl', 'a') as log:
    log.write(json.dumps(dict(argv=sys.argv[1:], prompt=prompt, cwd=os.getcwd(), pid=os.getpid(),
                              env=sorted(k for k in os.environ if k.upper().startswith('DNFT_') or k == 'CLAUDECODE'))) + '\\n')
def say(*content):
    print(json.dumps(dict(type='assistant', message=dict(content=list(content)))), flush=True)
session = sys.argv[sys.argv.index('--resume') + 1] if '--resume' in sys.argv else str(os.getpid())
def end(**fields):
    print(json.dumps(dict(type='result', session_id=session, **fields)), flush=True)
if prompt == 'crash':
    sys.exit('boom')
say(dict(type='tool_use', name='mcp__dn-famitracker__dnft_status', input={{}}))
if prompt == 'odd':
    for event in (dict(type='assistant', message='x'), dict(type='assistant', message=dict(content=['x', dict(type='text', text=None)]))):
        print(json.dumps(event), flush=True)
if prompt == 'linger':
    import signal, subprocess
    child = subprocess.Popen([sys.executable, '-c', 'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print(flush=True); time.sleep(60)'])
    (here / 'child').write_text(str(child.pid))
    time.sleep(0.5)
if prompt == 'wait':
    time.sleep(60)
if prompt == 'limit':
    end(is_error=True, result='Usage limit reached')
    sys.exit(1)
print('not json', flush=True)
say(dict(type='text', text='Respuesta: ' + prompt + '\\x1b[0m'))
end(is_error=False, result='ignored')
'''


CODEX = '''#!{python}
import json, os, sys
from pathlib import Path
if '--version' in sys.argv:
    sys.exit()
prompt = sys.stdin.read()
with open('codex.jsonl', 'a') as log:
    log.write(json.dumps(dict(argv=sys.argv[1:], prompt=prompt, private=os.path.exists({private!r}),
                              rules=Path({home!r}, 'AGENTS.md').read_text(), auth=os.path.exists({home!r} + '/auth.json'))) + '\\n')
def say(**event):
    print(json.dumps(event), flush=True)
say(type='thread.started', thread_id='thread-1')
say(type='error', message='Reconnecting')
say(type='item.completed', item=dict(type='error', message='a warning'))
say(type='item.started', item=dict(type='mcp_tool_call', tool='dnft_set_cell'))
if prompt == 'limit':
    say(type='turn.failed', error=dict(message='Usage limit reached'))
    sys.exit(1)
say(type='item.completed', item=dict(type='agent_message', text='Codex: ' + prompt))
say(type='turn.completed', usage=dict())
'''


class HelperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.scratch.cleanup)
        cls.host = native.build(cls.scratch.name)

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.fake = self.root / 'claude'
        self.fake.write_text(FAKE.format(python=sys.executable))
        self.fake.chmod(0o755)
        self.work = self.root / 'work'
        self.work.mkdir()
        for patch in (mock.patch.multiple(panel, POLL=0.02, GONE_WAIT=1, STARTUP_WAIT=1, KILL_WAIT=0.5, LOCK_WAIT=0.1),
                      mock.patch.dict(os.environ, {'DNFT_BRIDGE_TOKEN': 'secret', 'dnft_bridge_allow_write': '1',
                                                   'DNFT_MEDIA_ROOT': str(self.root / 'media'), 'CLAUDECODE': '1'})):
            patch.start()
            self.addCleanup(patch.stop)
        self.panel = native.PanelHost(self.host)
        self.addCleanup(self.panel.close)

    def helper(self, *agents, wait=True):
        bridge = panel.Bridge({'port': self.panel.port, 'token': native.TOKEN})
        thread = threading.Thread(target=panel.Helper(bridge, self.work, agents or [panel.Claude(str(self.fake))]).run)
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(self.panel.close)  # Runs first: closing the tracker ends the helper.
        offered = any(agent.available(self.work) for agent in agents) if agents else True
        while wait and offered and not self.panel.user()['agents'] and thread.is_alive():
            time.sleep(0.01)  # The window cannot send before an agent is offered.
        return thread

    def ask(self, prompt):
        self.assertTrue(self.panel.user('submit ' + prompt)['accepted'])
        return self.finish()

    def finish(self):
        text = ''
        for _ in range(500):
            shown = self.panel.user()
            text += shown['text']
            if shown['outcome']:
                return shown['outcome'], text
            time.sleep(0.02)
        self.fail('no outcome')

    def calls(self):
        return [json.loads(line) for line in (self.root / 'calls.jsonl').read_text().splitlines()]

    def option(self, call, name):
        return call['argv'][call['argv'].index(name) + 1]

    def test_answers_with_only_the_tracker_tools(self):
        self.helper()
        prompt = 'Más bajo, --resume "x" ' + 'ñ' * 900
        self.assertEqual(self.ask(prompt), (native.DONE, f'Respuesta: {prompt}[0m\n'))
        call, = self.calls()
        self.assertEqual((call['prompt'], call['env'], call['cwd']), (prompt, ['DNFT_MEDIA_ROOT'], str(self.work.resolve())))
        self.assertNotIn(prompt, call['argv'])
        for flag in ('-p', '--restricted', '--strict-mcp-config', '--disable-slash-commands'):
            self.assertIn(flag, call['argv'])
        self.assertEqual(self.option(call, '--tools'), '')
        self.assertEqual(self.option(call, '--allowedTools'), 'mcp__dn-famitracker')
        self.assertEqual(self.option(call, '--disallowedTools'), 'mcp__dn-famitracker__dnft_open')
        self.assertEqual(self.option(call, '--mcp-config'), str(self.work / 'mcp.json'))
        self.assertFalse([a for a in call['argv'] if 'skip-permissions' in a or 'bypass' in a.lower()])

    def test_conversation_continues_until_the_user_starts_a_new_one(self):
        self.helper()
        self.ask('one')
        self.ask('two')
        self.panel.user('new')
        self.ask('three')
        first, second, third = self.calls()
        self.assertNotIn('--resume', first['argv'])
        self.assertEqual(self.option(second, '--resume'), str(first['pid']))
        self.assertNotIn('--resume', third['argv'])

    def test_stop_ends_the_agent_process(self):
        self.helper()
        self.panel.user('submit wait')
        for _ in range(500):
            if self.panel.user()['activity']:
                break
            time.sleep(0.02)
        self.assertTrue(self.panel.user('cancel')['cancelling'])
        self.assertEqual(self.finish()[0], native.CANCELLED)
        with self.assertRaises(ProcessLookupError):
            os.kill(self.calls()[0]['pid'], 0)
        self.assertEqual(self.ask('again')[0], native.DONE)
        self.assertNotIn('--resume', self.calls()[1]['argv'])

    def test_failures_are_explained_in_the_panel(self):
        self.helper()
        self.assertEqual(self.ask('limit'), (native.FAILED, 'Usage limit reached\n'
                                              'The next message starts without the earlier context.\n'))
        outcome, text = self.ask('crash')
        self.assertEqual(outcome, native.FAILED)
        self.assertIn('stopped unexpectedly', text)
        self.assertIn('boom', (self.work / 'agent.log').read_text())

    def test_reopened_tracker_starts_a_new_conversation(self):
        self.helper()
        self.ask('one')
        bridge = panel.Bridge({'port': self.panel.port, 'token': native.TOKEN})
        helper = panel.Helper(bridge, self.work, [panel.Claude(str(self.fake))])
        with mock.patch.object(helper, 'bridge') as fake:
            fake.prompt.return_value = 'song'
            for instance in (7, 7, 8):  # Every tracker numbers its conversations from 1.
                fake.send.side_effect = lambda command, i=instance: dict(
                    id=1, state='running', cancel=False, conversation=1, instance=i, agent=0)
                helper.answer(dict(id=1, size=4, conversation=1, instance=instance, agent=0))
        first, second, third = self.calls()[1:]
        self.assertEqual(self.option(second, '--resume'), str(first['pid']))
        self.assertNotIn('--resume', third['argv'])

    def test_interrupted_answer_does_not_reuse_its_session(self):
        bridge = mock.Mock()
        bridge.prompt.return_value = 'one'
        bridge.send.return_value = dict(id=1, state='running', cancel=False)
        bridge.text.side_effect = panel.Gone
        helper = panel.Helper(bridge, self.work, [panel.Claude(str(self.fake))])
        for _ in range(2):
            with self.assertRaises(panel.Gone):
                helper.answer(dict(id=1, size=3, conversation=1, instance=1, agent=0))
        first, second = self.calls()
        self.assertNotIn('--resume', first['argv'] + second['argv'])

    def test_answer_ends_although_a_stubborn_child_keeps_the_output_open(self):
        self.helper()
        started = time.monotonic()
        self.assertEqual(self.ask('linger')[0], native.DONE)
        self.assertLess(time.monotonic() - started, 6)
        child = Path(f"/proc/{(self.root / 'child').read_text()}/stat")
        self.assertTrue(not child.exists() or child.read_text().rsplit(')', 1)[1].split()[0] == 'Z')

    def test_unexpected_events_are_ignored(self):
        self.helper()
        self.assertEqual(self.ask('odd'), (native.DONE, 'Respuesta: odd[0m\n'))

    def test_new_helper_takes_over_when_the_old_one_ends(self):
        with open(self.work / 'lock', 'w') as old, mock.patch.object(panel, 'LOCK_WAIT', 5), \
                mock.patch.object(panel, 'load_config', return_value={}), mock.patch.object(panel.Helper, 'run') as run:
            fcntl.flock(old, fcntl.LOCK_EX)
            thread = threading.Thread(target=panel.serve, args=(self.root / 'bridge.json', self.work))
            thread.start()
            time.sleep(0.3)
            run.assert_not_called()
            fcntl.flock(old, fcntl.LOCK_UN)
            thread.join(5)
            run.assert_called_once_with()

    def test_ending_the_helper_ends_its_agent(self):
        code = ('import sys; from pathlib import Path; import dnft_agent_panel as p; root = Path(sys.argv.pop()); '
                "p.CONFIG = root / 'x'; p.WORK = root / 'work'; "
                f"p.Claude.__init__.__defaults__ = (str(root / 'claude'),); p.load_config = lambda _: dict(port={self.panel.port}, token={native.TOKEN!r}); p.main()")
        env = dict(os.environ, PYTHONPATH=str(native.ROOT / 'tools'), PATH=f"{self.root}:{os.environ['PATH']}")
        helper = subprocess.Popen([sys.executable, '-c', code, str(self.root)], env=env)
        self.addCleanup(helper.wait)
        self.addCleanup(helper.kill)
        self.panel.user('agent Claude Code')
        self.panel.user('submit wait')
        for _ in range(500):
            if self.panel.user()['activity']:
                break
            time.sleep(0.02)
        helper.terminate()
        self.assertEqual(helper.wait(10), 1)
        with self.assertRaises(ProcessLookupError):
            os.kill(self.calls()[0]['pid'], 0)

    def test_missing_agent_is_explained(self):
        self.helper(panel.Claude(str(self.root / 'absent')))
        outcome, text = self.ask('hi')
        self.assertEqual(outcome, native.FAILED)
        self.assertIn('No supported agent was found', text)
        self.assertEqual(self.panel.user()['agents'], 0)

    def test_agent_removed_while_open_is_explained(self):
        self.helper()
        self.ask('one')
        self.fake.unlink()
        outcome, text = self.ask('two')
        self.assertEqual((outcome, text), (native.FAILED, 'Claude Code could not be started.\n'))

    def codex(self):
        home = self.root / 'codex-home'
        home.mkdir()
        (home / 'AGENTS.md').write_text('user rules')
        (home / 'auth.json').write_text('{}')
        program = self.root / 'bin' / 'codex'
        program.parent.mkdir()
        program.write_text(CODEX.format(python=sys.executable, home=str(home), private=str(Path.home() / '.bashrc')))
        program.chmod(0o755)
        (self.work / 'mcp.json').write_text(json.dumps({'mcpServers': {panel.SERVER: {
            'command': sys.executable, 'args': ['server ñ.py', '--config', 'x']}}}))
        patch = mock.patch.dict(os.environ, CODEX_HOME=str(home))
        patch.start()
        self.addCleanup(patch.stop)
        return panel.Codex(str(program))

    def inside(self, codex, code):
        argv = codex.sandbox(self.work, Path(codex.program)) + [sys.executable, '-c', code]
        result = subprocess.run(argv, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    @unittest.skipUnless(shutil.which('bwrap'), 'needs bubblewrap')
    def test_codex_sandbox_reaches_no_service_and_cannot_change_its_settings(self):
        codex = self.codex()
        home = self.root / 'codex-home'
        (home / 'hooks.json').write_text('{}')
        (home / 'deep').mkdir()
        (home / 'deep/rules.md').write_text('linked rules')
        (home / 'AGENTS.override.md').symlink_to(home / 'deep/rules.md')
        seen = self.inside(codex, '''
import json, os, stat
sockets = [os.path.join(d, n) for d, _, names in os.walk('/run') for n in names
           if stat.S_ISSOCK(os.lstat(os.path.join(d, n)).st_mode)]
home = os.environ['CODEX_HOME']
def write(name):
    try:
        open(os.path.join(home, name), 'a').close()
        return True
    except OSError:
        return False
print(json.dumps(dict(sockets=[s for s in sockets if not s.startswith('/run/systemd/resolve/')],
    names=os.path.exists('/etc/resolv.conf'), hooks=write('hooks.json'), session=write('session'),
    override=open(home + '/AGENTS.override.md').read())))''')
        self.assertEqual(seen, dict(sockets=[], names=os.path.exists('/etc/resolv.conf'), hooks=False, session=True,
                                    override=''))

    @unittest.skipUnless(shutil.which('bwrap'), 'needs bubblewrap')
    def test_codex_from_npm_under_home_works_and_a_broken_one_is_not_offered(self):
        self.codex()
        home = self.root / 'user'
        package = home / '.npm-global/lib/node_modules/@openai/codex/bin'
        vendor = home / '.npm-global/lib/node_modules/@openai/codex-linux/codex'
        package.mkdir(parents=True)
        vendor.parent.mkdir()
        vendor.write_text('#!/bin/sh\nexit 0\n')
        vendor.chmod(0o755)
        (package / 'codex.js').write_text(f'#!/bin/sh\nexec {vendor}\n')
        (package / 'codex.js').chmod(0o755)
        link = home / '.npm-global/bin/codex'
        link.parent.mkdir()
        link.symlink_to(package / 'codex.js')
        with mock.patch.object(Path, 'home', return_value=home):
            self.assertTrue(panel.Codex(str(link)).available(self.work))
            vendor.unlink()
            self.assertFalse(panel.Codex(str(link)).available(self.work))
            with mock.patch.dict(os.environ, CODEX_HOME=str(home / 'absent')):
                self.assertFalse(panel.Codex(str(link)).available(self.work))

    @unittest.skipUnless(shutil.which('bwrap'), 'needs bubblewrap')
    def test_codex_runs_without_the_users_files_and_rules(self):
        self.helper(panel.Claude(str(self.fake)), self.codex())
        self.ask('one')
        self.assertEqual(self.panel.user()['agents'], 2)
        self.assertTrue(self.panel.user('agent Codex')['accepted'])
        self.assertEqual(self.ask('dos ñ'), (native.DONE, 'Codex: dos ñ\n'), (self.work / 'agent.log').read_text())
        self.assertEqual(self.ask('three')[0], native.DONE)
        self.assertEqual(self.ask('limit'), (native.FAILED, 'Usage limit reached\n'
                                             'The next message starts without the earlier context.\n'))
        first, second, _ = [json.loads(line) for line in (self.work / 'codex.jsonl').read_text().splitlines()]
        self.assertEqual((first['private'], first['rules'], first['auth']), (False, '', True))
        self.assertEqual((self.root / 'codex-home/AGENTS.md').read_text(), 'user rules')
        self.assertNotIn('resume', first['argv'])
        self.assertEqual(second['argv'][-3:], ['resume', 'thread-1', '-'])
        settings = tomllib.loads('\n'.join(second['argv'][i + 1] for i, a in enumerate(second['argv']) if a == '-c'))
        server = settings['mcp_servers'][panel.SERVER]
        self.assertEqual((server['args'], server['disabled_tools']), (['server ñ.py', '--config', 'x'], ['dnft_open']))
        self.assertIs(settings['features']['shell_tool'], False)
        self.assertEqual(first['argv'][first['argv'].index('-s') + 1], 'read-only')
        self.assertFalse([a for a in first['argv'] if 'bypass' in a])

    def test_codex_is_offered_only_with_its_sandbox(self):
        codex = self.codex()
        with mock.patch.object(panel.shutil, 'which', side_effect=lambda name: None if name == 'bwrap' else name):
            self.assertFalse(codex.available(self.work))
            self.assertEqual([a.name for a in panel.Helper(None, self.work, [panel.Claude(), codex]).agents], ['Claude Code'])

    def test_closing_the_tracker_ends_agent_and_helper(self):
        thread = self.helper()
        self.panel.user('submit wait')
        for _ in range(500):
            if self.panel.user()['activity']:
                break
            time.sleep(0.02)
        self.panel.close()
        thread.join(15)
        self.assertFalse(thread.is_alive())
        with self.assertRaises(ProcessLookupError):
            os.kill(self.calls()[0]['pid'], 0)

    def test_request_left_by_a_dead_helper_is_released(self):
        self.panel.user('submit one')
        self.panel.raw('panel_start 1')
        self.helper(wait=False)  # Waiting would read the outcome.
        self.assertEqual(self.finish()[0], native.FAILED)

    def test_long_text_is_split_between_characters(self):
        bridge = panel.Bridge({'port': self.panel.port, 'token': native.TOKEN})
        self.panel.user('submit one')
        self.panel.raw('panel_start 1')
        text = 'a' + 'ñ€' * 4000
        bridge.text(1, text)
        self.assertEqual(self.panel.user()['text'], text)

    def test_old_tracker_without_panel_ends_the_helper(self):
        bridge = mock.Mock()
        bridge.send.side_effect = panel.Rejected('unknown_command')
        panel.Helper(bridge, self.work).run()
        bridge.send.assert_called_once_with('panel_poll')

    def test_generated_mcp_file_has_no_credential_and_one_helper_runs(self):
        config = self.root / 'private' / 'bridge.json'
        panel.load_config(config, create=True)
        token = json.loads(config.read_text())['token']
        with mock.patch.object(panel.Helper, 'run', autospec=True) as run:
            run.side_effect = lambda helper: panel.serve(config, self.work)  # A second one finds the lock.
            panel.serve(config, self.work)
        self.assertEqual(run.call_count, 1)
        server = json.loads((self.work / 'mcp.json').read_text())['mcpServers']['dn-famitracker']
        self.assertEqual(server['args'], [str(native.ROOT / 'tools/dnft_mcp.py'), '--config', str(config)])
        self.assertNotIn(token, (self.work / 'mcp.json').read_text())


if __name__ == '__main__':
    unittest.main()
