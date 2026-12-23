"""Panel helper against the real bridge and session, with a fake `claude`; no model is called."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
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
                              env=[k for k in os.environ if k.upper().startswith('DNFT_')])) + '\\n')
def say(*content):
    print(json.dumps(dict(type='assistant', message=dict(content=list(content)))), flush=True)
def end(**fields):
    print(json.dumps(dict(type='result', **fields)), flush=True)
if prompt == 'crash':
    sys.exit('boom')
say(dict(type='tool_use', name='mcp__dn-famitracker__dnft_status', input={{}}))
if prompt == 'wait':
    time.sleep(60)
if prompt == 'limit':
    end(is_error=True, result='Usage limit reached')
    sys.exit(1)
print('not json', flush=True)
say(dict(type='text', text='Respuesta: ' + prompt + '\\x1b[0m'))
end(is_error=False, result='ignored')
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
        for patch in (mock.patch.multiple(panel, POLL=0.02, GONE_WAIT=1, STARTUP_WAIT=1),
                      mock.patch.dict(os.environ, {'DNFT_BRIDGE_TOKEN': 'secret', 'dnft_bridge_allow_write': '1'})):
            patch.start()
            self.addCleanup(patch.stop)
        self.panel = native.PanelHost(self.host)
        self.addCleanup(self.panel.close)

    def helper(self, program=None):
        bridge = panel.Bridge({'port': self.panel.port, 'token': native.TOKEN})
        thread = threading.Thread(target=panel.Helper(bridge, self.work, program or str(self.fake)).run)
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(self.panel.close)  # Runs first: closing the tracker ends the helper.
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
        self.assertEqual(self.ask(prompt), (native.DONE, f'[dnft_status]\nRespuesta: {prompt}[0m\n'))
        call, = self.calls()
        self.assertEqual((call['prompt'], call['env'], call['cwd']), (prompt, [], str(self.work.resolve())))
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
        session = self.option(first, '--session-id')
        self.assertEqual(self.option(second, '--resume'), session)
        self.assertNotEqual(self.option(third, '--session-id'), session)

    def test_stop_ends_the_agent_process(self):
        self.helper()
        self.panel.user('submit wait')
        for _ in range(500):
            if self.panel.user()['text']:
                break
            time.sleep(0.02)
        self.assertTrue(self.panel.user('cancel')['cancelling'])
        self.assertEqual(self.finish()[0], native.CANCELLED)
        with self.assertRaises(ProcessLookupError):
            os.kill(self.calls()[0]['pid'], 0)
        self.assertEqual(self.ask('again')[0], native.DONE)
        self.assertIn('--session-id', self.calls()[1]['argv'])

    def test_failures_are_explained_in_the_panel(self):
        self.helper()
        self.assertEqual(self.ask('limit'), (native.FAILED, '[dnft_status]\nUsage limit reached\n'))
        outcome, text = self.ask('crash')
        self.assertEqual(outcome, native.FAILED)
        self.assertIn('stopped unexpectedly', text)
        self.assertIn('boom', (self.work / 'agent.log').read_text())

    def test_missing_agent_is_explained(self):
        self.helper(str(self.root / 'absent'))
        outcome, text = self.ask('hi')
        self.assertEqual(outcome, native.FAILED)
        self.assertIn('Claude Code was not found', text)

    def test_closing_the_tracker_ends_agent_and_helper(self):
        thread = self.helper()
        self.panel.user('submit wait')
        for _ in range(500):
            if self.panel.user()['text']:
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
        self.helper()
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
