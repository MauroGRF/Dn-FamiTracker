"""Agent panel session and bridge verbs through real TCP; the MFC window is not covered."""
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOKEN = '0123456789abcdef' * 2
IDLE, QUEUED, RUNNING = range(3)
NONE, DONE, FAILED, CANCELLED, LOST = range(5)


def build(folder):
    host = str(Path(folder) / 'panel-host')
    result = subprocess.run(['g++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-Wno-unused-parameter', '-pthread',
                             '-ISource', 'Source/LocalAgentBridge.cpp', 'tests/panel_host.cpp', '-o', host],
                            cwd=ROOT, capture_output=True, text=True, timeout=90)
    if result.returncode:
        raise AssertionError((result.returncode, result.stdout, result.stderr))
    return host


class PanelHost:
    """The user's side of one running panel host."""
    def __init__(self, host, write=None):
        with socket.socket() as reserve:
            reserve.bind(('127.0.0.1', 0))
            self.port = reserve.getsockname()[1]
        env = dict(os.environ, DNFT_BRIDGE_PORT=str(self.port), DNFT_BRIDGE_TOKEN=TOKEN)
        env.pop('DNFT_BRIDGE_ALLOW_WRITE', None)
        if write is not None:
            env['DNFT_BRIDGE_ALLOW_WRITE'] = write
        self.process = subprocess.Popen([host], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.write = json.loads(self.process.stdout.readline())['write']

    def user(self, command='show'):
        self.process.stdin.write(command + '\n')
        self.process.stdin.flush()
        reply = json.loads(self.process.stdout.readline())
        reply['text'] = bytes.fromhex(reply['text']).decode()
        return reply

    def close(self):
        if self.process.poll() is None:
            self.process.stdin.close()
            self.process.wait(timeout=5)
        self.process.stdout.close()

    def raw(self, command, token=TOKEN):
        with socket.create_connection(('127.0.0.1', self.port), timeout=5) as connection:
            connection.sendall(f'{token}\t{command}\n'.encode())
            reply = b''
            while chunk := connection.recv(65536):
                reply += chunk
        return json.loads(reply)


class PanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.scratch.cleanup)
        cls.host = build(cls.scratch.name)

    def start(self, write=None):
        panel = PanelHost(self.host, write)
        self.addCleanup(panel.close)
        return panel

    def reject(self, panel, command, error, token=TOKEN):
        self.assertEqual(panel.raw(command, token), {'ok': False, 'error': error}, command)

    def poll(self, panel):
        reply = panel.raw('panel_poll')
        self.assertEqual((reply.pop('ok'), reply.pop('protocol')), (True, 1))
        self.assertIs(type(reply.pop('instance')), int)
        self.assertIs(type(reply.pop('agent')), int)
        return reply

    def text(self, panel, identity, text):
        return panel.raw(f'panel_text {identity} {text.encode().hex()}')

    def test_prompt_round_trip(self):
        panel = self.start()
        self.assertEqual(self.poll(panel), dict(state='idle', id=0, size=0, cancel=False, conversation=1))
        prompt = 'Hacé un bajo más ágil, ñandú ' + 'é' * 900
        self.assertTrue(panel.user('submit ' + prompt)['accepted'])
        size = len(prompt.encode())
        self.assertEqual(self.poll(panel), dict(state='queued', id=1, size=size, cancel=False, conversation=1))
        data, offset = b'', 0
        while offset is not None:
            page = panel.raw(f'panel_read 1 {offset}')
            self.assertEqual((page['id'], page['offset']), (1, offset))
            data += bytes.fromhex(page['data'])
            offset = page['next']
        self.assertEqual(data.decode(), prompt)
        self.assertEqual(panel.raw('panel_start 1'), dict(ok=True, protocol=1, id=1))
        self.assertEqual(self.poll(panel)['state'], 'running')
        self.text(panel, 1, 'Listo:\n')
        self.text(panel, 1, '\tbajo añadido')
        self.assertEqual(panel.raw('panel_end 1 done'), dict(ok=True, protocol=1, id=1))
        shown = panel.user()
        self.assertEqual((shown['text'], shown['outcome'], shown['state']), ('Listo:\n\tbajo añadido', DONE, IDLE))
        self.assertEqual((panel.user()['text'], panel.user()['outcome']), ('', NONE))

    def test_one_prompt_at_a_time_with_bounded_size(self):
        panel = self.start()
        self.assertFalse(panel.user('submit  \t ')['accepted'])
        self.assertFalse(panel.user('fill 4001')['accepted'])
        self.assertEqual(self.poll(panel)['state'], 'idle')
        self.assertTrue(panel.user('fill 4000')['accepted'])
        self.assertFalse(panel.user('submit another')['accepted'])
        self.assertEqual(self.poll(panel)['size'], 4000)

    def test_stop_before_and_while_running(self):
        panel = self.start()
        panel.user('submit one')
        stopped = panel.user('cancel')
        self.assertEqual((stopped['state'], stopped['outcome']), (IDLE, CANCELLED))
        self.reject(panel, 'panel_start 1', 'conflict')
        panel.user('submit two')
        panel.raw('panel_start 2')
        stopping = panel.user('cancel')
        self.assertEqual((stopping['state'], stopping['cancelling'], stopping['outcome']), (RUNNING, True, NONE))
        self.assertTrue(self.poll(panel)['cancel'])
        panel.raw('panel_end 2 cancelled')
        self.assertEqual(panel.user()['outcome'], CANCELLED)
        self.assertFalse(self.poll(panel)['cancel'])

    def test_new_conversation_is_announced(self):
        panel = self.start()
        panel.user('submit one')
        panel.raw('panel_start 1')
        self.assertTrue(panel.user('new')['cancelling'])
        self.assertEqual({k: self.poll(panel)[k] for k in ('cancel', 'conversation')}, dict(cancel=True, conversation=2))

    def test_new_conversation_hides_the_end_of_the_old_one(self):
        panel = self.start()
        panel.user('submit one')
        self.assertEqual(panel.user('new')['outcome'], NONE)  # Still queued.
        panel.user('submit two')
        panel.raw('panel_start 2')
        self.text(panel, 2, 'early')
        self.assertEqual(panel.user('new')['text'], '')
        self.assertTrue(self.text(panel, 2, 'late')['ok'])
        panel.raw('panel_end 2 cancelled')
        shown = panel.user()
        self.assertEqual((shown['text'], shown['outcome'], shown['state']), ('', NONE, IDLE))
        panel.user('submit three')
        panel.raw('panel_start 3')
        self.text(panel, 3, 'shown')
        panel.raw('panel_end 3 done')
        shown = panel.user()
        self.assertEqual((shown['text'], shown['outcome']), ('shown', DONE))

    def agents(self, panel, *names):
        return panel.raw('panel_agents ' + '\n'.join(names).encode().hex())

    def test_agent_choice(self):
        panel = self.start()
        self.assertEqual(self.agents(panel, 'One', 'Two'), dict(ok=True, protocol=1, count=2))
        self.assertEqual((panel.user()['agent'], panel.raw('panel_poll')['agent']), ('One', 0))
        before = panel.raw('panel_poll')['conversation']
        self.assertTrue(panel.user('agent One')['accepted'])
        self.assertEqual(panel.raw('panel_poll')['conversation'], before)
        self.assertTrue(panel.user('agent Two')['accepted'])
        reply = panel.raw('panel_poll')
        self.assertEqual((reply['agent'], reply['conversation']), (1, before + 1))
        self.agents(panel, 'Two', 'One')  # The choice follows the name, not the position.
        reply = panel.raw('panel_poll')
        self.assertEqual((reply['agent'], reply['conversation']), (0, before + 1))
        panel.user('submit one')
        self.assertFalse(panel.user('agent One')['accepted'])
        self.agents(panel, 'One')  # The queued prompt was for an agent that is gone.
        shown = panel.user()
        self.assertEqual((shown['state'], shown['outcome'], shown['agent']), (IDLE, LOST, 'One'))

    def test_agent_removed_while_answering_is_replaced_afterwards(self):
        panel = self.start()
        self.agents(panel, 'One', 'Two')
        panel.user('agent Two')
        panel.user('submit one')
        panel.raw('panel_start 1')
        self.agents(panel, 'One')
        self.assertEqual((panel.user()['state'], panel.user()['agent']), (RUNNING, 'Two'))
        panel.raw('panel_end 1 done')
        self.assertEqual((panel.user()['agent'], panel.raw('panel_poll')['agent']), ('One', 0))

    def test_remembered_agent_is_used_when_offered(self):
        panel = self.start()
        panel.user('agent Two')
        self.agents(panel, 'One', 'Two')
        self.assertEqual((panel.user()['agent'], panel.raw('panel_poll')['agent']), ('Two', 1))

    def test_agent_list_and_activity_grammar(self):
        panel = self.start()
        for names in ([''], ['a', ''], ['a', 'a'], ['a\tb'], ['a\x1b']):
            self.assertEqual(self.agents(panel, *names)['error'], 'malformed', names)
        self.reject(panel, 'panel_agents', 'malformed')
        self.reject(panel, 'panel_agents 61 61', 'malformed')
        self.reject(panel, 'panel_agents ' + '61' * 81, 'too_large')
        self.assertEqual(panel.user()['agents'], 0)
        self.reject(panel, 'panel_activity 0 61', 'conflict')
        panel.user('submit one')
        self.reject(panel, 'panel_activity 1 61', 'conflict')
        panel.raw('panel_start 1')
        self.reject(panel, 'panel_activity 1 610a', 'malformed')
        self.reject(panel, 'panel_activity 1 ' + '61' * 65, 'too_large')
        panel.raw('panel_activity 1 ' + b'Reading'.hex())
        self.assertEqual((panel.user()['activity'], panel.user()['text']), ('Reading', ''))
        panel.raw('panel_end 1 done')
        self.assertEqual(panel.user()['activity'], '')

    def test_each_tracker_has_its_own_instance(self):
        first, second = self.start(), self.start()
        self.assertEqual(first.raw('panel_poll')['instance'], first.raw('panel_poll')['instance'])
        self.assertNotEqual(first.raw('panel_poll')['instance'], second.raw('panel_poll')['instance'])

    def test_unclaimed_prompt_is_released_without_a_helper(self):
        panel = self.start()
        self.poll(panel)
        panel.user('submit one')
        self.assertEqual(panel.user('tick 299')['state'], QUEUED)
        lost = panel.user('tick 1')
        self.assertEqual((lost['state'], lost['outcome']), (IDLE, LOST))
        self.reject(panel, 'panel_start 1', 'conflict')

    def test_late_or_repeated_helper_messages_conflict(self):
        panel = self.start()
        for command in ('panel_read 0 0', 'panel_start 0', 'panel_text 0 61', 'panel_end 0 done'):
            self.reject(panel, command, 'conflict')
        panel.user('submit one')
        self.reject(panel, 'panel_text 1 61', 'conflict')  # Not claimed yet.
        self.reject(panel, 'panel_end 1 done', 'conflict')
        panel.raw('panel_start 1')
        self.reject(panel, 'panel_start 1', 'conflict')  # Claimed once.
        panel.raw('panel_end 1 failed')
        self.assertEqual(panel.user()['outcome'], FAILED)
        panel.user('submit two')
        panel.raw('panel_start 2')
        self.reject(panel, 'panel_text 1 61', 'conflict')
        self.assertEqual(panel.user()['text'], '')

    def test_lost_helper_releases_the_panel(self):
        panel = self.start()
        self.assertFalse(panel.user()['connected'])
        self.poll(panel)
        self.assertTrue(panel.user('tick 59')['connected'])
        self.assertFalse(panel.user('tick 1')['connected'])
        panel.user('submit one')
        panel.raw('panel_start 1')
        self.poll(panel)
        self.assertEqual(panel.user('tick 299')['state'], RUNNING)
        lost = panel.user('tick 1')
        self.assertEqual((lost['state'], lost['outcome']), (IDLE, LOST))
        self.reject(panel, 'panel_text 1 61', 'conflict')

    def test_grammar_limits_and_credential(self):
        panel = self.start()
        panel.user('submit one')
        panel.raw('panel_start 1')
        for command in ('panel_poll ', 'panel_poll 1', 'panel_read 1', 'panel_read 01 0', 'panel_read 1 -1',
                        'panel_read 1 0 0', 'panel_start', 'panel_start 1 1', 'panel_text 1', 'panel_text 1 6',
                        'panel_text 1 6A', 'panel_text 1 zz', 'panel_text 1 00', 'panel_text 1 0d', 'panel_text 1 1b',
                        'panel_text 1 7f', 'panel_end 1', 'panel_end 1 lost', 'panel_end 1 done now'):
            with self.subTest(command=command):
                self.reject(panel, command, 'malformed')
        self.reject(panel, 'panel_read 1 3', 'out_of_range')
        self.reject(panel, 'panel_other 1', 'unknown_command')
        self.assertTrue(panel.raw('panel_text 1 ' + '61' * 4096)['ok'])
        self.reject(panel, 'panel_text 1 ' + '61' * 4097, 'too_large')
        self.reject(panel, 'panel_text 1 ' + '61' * 8172, 'too_large')  # Just over the request limit.
        self.reject(panel, 'panel_read 1 ' + '0' * 210, 'too_large')  # Other verbs keep the small limit.
        for command in ('panel_poll', 'panel_text 1 62', 'panel_end 1 done'):
            self.reject(panel, command, 'unauthorized', 'b' * 32)
        shown = panel.user()
        self.assertEqual((shown['text'], shown['state']), ('a' * 4096, RUNNING))

    def test_write_permission_is_visible_to_the_panel(self):
        self.assertFalse(self.start().write)
        self.assertFalse(self.start('0').write)
        self.assertTrue(self.start('1').write)


if __name__ == '__main__':
    unittest.main()
