#!/usr/bin/env python3
"""Run the user's Claude Code for prompts typed in the tracker's Agent panel.

Polls the local bridge; nothing is spent until the user sends a prompt. The agent
gets the tracker's MCP tools only: no shell, files, web, plugins or user settings.
Song edits stay disabled unless the user opened the tracker with editing enabled.
DNFT_PANEL_MODEL optionally selects the model.
"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import queue
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import uuid

import dnft_media
from dnft_bridge_config import ConfigError, load_config

REPO = Path(__file__).resolve().parents[1]
CONFIG = REPO / '.dnft-private/bridge.json'
WORK = REPO / 'artifacts' / 'agent-panel'
SERVER = 'dn-famitracker'
POLL = 0.4
STARTUP_WAIT = 60  # Seconds for a tracker to appear.
GONE_WAIT = 10  # Seconds without a bridge before assuming the tracker closed.
LOCK_WAIT = 20  # Longer than GONE_WAIT: outlive the helper of a tracker that just closed.
KILL_WAIT = 3
# Identity of a Claude Code session that may have started us; provider settings are kept.
NESTED = ('CLAUDECODE', 'CLAUDE_PID', 'CLAUDE_EFFORT', 'CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE_EXECPATH',
          'CLAUDE_CODE_MESSAGING_', 'CLAUDE_CODE_SESSION_', 'CLAUDE_CODE_CHILD_', 'CLAUDE_CODE_STARTER_')
TEXT_BYTES = 4096
SYSTEM_PROMPT = (
    'You are the music assistant inside Dn-FamiTracker, a NES/Famicom tracker. The user writes in a small '
    'plain-text panel next to the song. Answer in the language of the user, briefly, without Markdown. '
    'Use the tools to read the open song before talking about it or editing it, and check your edits by reading '
    'them back. Edit only what the user asked for. If edits are disabled, explain that the tracker must be opened '
    'with editing enabled. You cannot save the song; the user can undo your edits with Ctrl+Z.')


class Gone(Exception):
    """No tracker answers on the bridge."""


class Rejected(Exception):
    """The tracker answered with an error code."""


class Bridge:
    def __init__(self, config):
        self.config = config

    def send(self, command):
        try:
            with socket.create_connection(('127.0.0.1', self.config['port']), timeout=4) as connection:
                connection.sendall(f"{self.config['token']}\t{command}\n".encode('ascii'))
                raw = b''
                while chunk := connection.recv(65536):
                    raw += chunk
                    if len(raw) > 65536:
                        raise Gone()
            reply = json.loads(raw)
        except (OSError, ValueError):
            raise Gone() from None
        if type(reply) is not dict or reply.get('ok') is not True:
            raise Rejected(reply.get('error') if type(reply) is dict else None)
        return reply

    def retry(self, command):
        """Repeat only while no answer arrives and the tracker may be busy."""
        deadline = time.monotonic() + GONE_WAIT
        while True:
            try:
                return self.send(command)
            except Gone:
                if time.monotonic() > deadline:
                    raise
                time.sleep(POLL)

    def prompt(self, identity, size):
        data, offset = b'', 0
        while offset is not None:
            page = self.retry(f'panel_read {identity} {offset}')
            data += bytes.fromhex(page['data'])
            offset = page['next']
        if len(data) != size:
            raise Rejected('size')
        return data.decode('utf-8', 'replace')

    def text(self, identity, text):
        clean = ''.join(c for c in text.replace('\r\n', '\n') if c in '\t\n' or (c >= ' ' and c != '\x7f'))
        data = clean.encode('utf-8', 'replace')
        while data:
            end = min(len(data), TEXT_BYTES)
            while end < len(data) and data[end] & 0xC0 == 0x80:
                end -= 1  # Never split a UTF-8 character between messages.
            # Not repeated: a lost reply could mean the text was already shown.
            self.send(f'panel_text {identity} {data[:end].hex()}')
            data = data[end:]


def command(program, work, session, resume, model=None):
    argv = [program, '-p', '--restricted', '--tools', '', '--strict-mcp-config', '--mcp-config', str(work / 'mcp.json'),
            '--allowedTools', f'mcp__{SERVER}', '--disallowedTools', f'mcp__{SERVER}__dnft_open',
            '--disable-slash-commands', '--system-prompt', SYSTEM_PROMPT, '--output-format', 'stream-json', '--verbose',
            '--resume' if resume else '--session-id', session]
    return argv + (['--model', model] if model else [])


def agent_environment():
    # The credential and the edit opt-in stay out; the media folder must match the tracker's.
    return {key: value for key, value in os.environ.items() if key == 'DNFT_MEDIA_ROOT' or
            not (key.upper().startswith('DNFT_') or key.startswith(NESTED))}


def describe(event):
    """Panel text for one stream event: answers in full, tool calls by name."""
    if event.get('type') != 'assistant':
        return ''
    text = ''
    message = event.get('message')
    content = message.get('content') if type(message) is dict else None
    for part in content if type(content) is list else []:
        if type(part) is not dict:
            continue
        if part.get('type') == 'text' and str(part.get('text') or '').strip():
            text += str(part['text']).strip() + '\n'
        elif part.get('type') == 'tool_use':
            text += '[' + str(part.get('name', '')).rsplit('__', 1)[-1] + ']\n'
    return text


class Agent:
    """One agent process; a reader thread turns its stream into events."""
    def __init__(self, argv, work, prompt):
        self.events = queue.Queue()
        self.log = open(work / 'agent.log', 'wb')
        try:
            self.process = subprocess.Popen(argv, cwd=work, env=agent_environment(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=self.log, start_new_session=True)
        except OSError:
            self.log.close()
            raise
        threading.Thread(target=self.read, args=(prompt,), daemon=True).start()

    def read(self, prompt):
        try:
            self.process.stdin.write(prompt.encode('utf-8'))
            self.process.stdin.close()
        except OSError:
            pass  # The exit code reports the failure.
        with self.process.stdout as stream:  # Closed here: closing it elsewhere waits for this read.
            for line in stream:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if type(event) is dict:
                    self.events.put(event)
        self.events.put(None)

    def stop(self, finished=False):
        """End the whole process group; a finished agent first gets time to exit by itself."""
        if finished:
            self.wait()
        for sign in (signal.SIGTERM, signal.SIGKILL):  # Always both: children may ignore the first.
            try:
                os.killpg(self.process.pid, sign)
            except ProcessLookupError:
                break
            self.wait()
        self.process.wait()
        self.log.close()

    def wait(self):
        try:
            self.process.wait(KILL_WAIT)
        except subprocess.TimeoutExpired:
            pass


class Helper:
    def __init__(self, bridge, work, program='claude'):
        self.bridge, self.work, self.program = bridge, work, program
        self.conversation = self.session = None
        self.resume = False

    def answer(self, state):
        identity = state['id']
        prompt = self.bridge.prompt(identity, state['size'])
        self.bridge.send(f'panel_start {identity}')
        conversation = state['instance'], state['conversation']
        if conversation != self.conversation or self.session is None:
            self.conversation, self.session, self.resume = conversation, str(uuid.uuid4()), False
        # Kept only after a complete answer: an interrupted session cannot be reused or trusted.
        session, resume, self.session = self.session, self.resume, None
        program = shutil.which(self.program)
        if program is None:
            self.bridge.text(identity, 'Claude Code was not found. Install it and sign in, then try again.\n')
            return self.bridge.retry(f'panel_end {identity} failed')
        try:
            agent = Agent(command(program, self.work, session, resume, os.environ.get('DNFT_PANEL_MODEL')),
                          self.work, prompt)
        except OSError:
            self.bridge.text(identity, 'Claude Code could not be started.\n')
            return self.bridge.retry(f'panel_end {identity} failed')
        outcome, result, seen = 'failed', None, time.monotonic()
        try:
            while True:
                try:
                    event = agent.events.get(timeout=POLL)
                except queue.Empty:
                    event = {}
                if event is None:
                    break
                if event.get('type') == 'result':
                    result = event
                if text := describe(event):
                    self.bridge.text(identity, text)
                if result is not None:
                    break  # Do not wait for children that keep the output open.
                try:
                    now = self.bridge.send('panel_poll')
                    seen = time.monotonic()
                except Gone:
                    if time.monotonic() - seen > GONE_WAIT:
                        raise
                    continue
                if now['id'] != identity or now['state'] != 'running':
                    return None  # The panel gave up on this request.
                if now['cancel']:
                    outcome = 'cancelled'
                    break
            if outcome != 'cancelled':
                if result is None:
                    self.bridge.text(identity, f'The agent stopped unexpectedly. Details: {self.work / "agent.log"}\n')
                elif result.get('is_error'):
                    self.bridge.text(identity, str(result.get('result') or 'The agent stopped with an error.') + '\n')
                else:
                    outcome, self.session, self.resume = 'done', session, True
            if outcome != 'done':
                self.bridge.text(identity, 'The next message starts without the earlier context.\n')
        finally:
            agent.stop(finished=result is not None)
        return self.bridge.retry(f'panel_end {identity} {outcome}')

    def run(self):
        """Serve one tracker; return when it closes or has no panel."""
        deadline = time.monotonic() + STARTUP_WAIT
        while True:
            try:
                state = self.bridge.send('panel_poll')
                deadline = time.monotonic() + GONE_WAIT
                if state['state'] == 'queued':
                    self.answer(state)
                elif state['state'] == 'running':
                    # Left by a helper that ended; nobody else holds the lock.
                    self.bridge.send(f"panel_end {state['id']} failed")
            except Rejected as error:
                if str(error) in ('unknown_command', 'unauthorized'):
                    return
            except Gone:
                if time.monotonic() > deadline:
                    return
            time.sleep(POLL)


def serve(config_path=CONFIG, work=WORK):
    work.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(work / 'lock', 'w') as lock:
        deadline = time.monotonic() + LOCK_WAIT
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    return  # The other helper is still serving a tracker.
                time.sleep(POLL)
        # The file names the private configuration; it never contains the credential.
        (work / 'mcp.json').write_text(json.dumps({'mcpServers': {SERVER: {
            'type': 'stdio', 'command': sys.executable,
            'args': [str(REPO / 'tools/dnft_mcp.py'), '--config', str(config_path)]}}}))
        Helper(Bridge(load_config(config_path)), work).run()


def launch():
    """Start the helper detached; the tracker opens even if this fails."""
    python = REPO / 'artifacts/mcp-venv/bin/python'  # The agent's MCP server needs its packages.
    if not python.is_file():
        return
    try:
        subprocess.Popen([str(python), str(Path(__file__).resolve())], cwd=dnft_media.REPO, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        pass


def main():
    argparse.ArgumentParser(description=__doc__, allow_abbrev=False).parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))  # Unwind, so a running agent is ended too.
    try:
        serve(CONFIG, WORK)
    except ConfigError as error:
        sys.exit(str(error))


if __name__ == '__main__':
    main()
