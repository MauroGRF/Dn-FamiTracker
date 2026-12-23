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
KILL_WAIT = 3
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


def describe(event):
    """Panel text for one stream event: answers in full, tool calls by name."""
    if event.get('type') != 'assistant':
        return ''
    text = ''
    content = event.get('message', {}).get('content')
    for part in content if type(content) is list else []:
        if part.get('type') == 'text' and part.get('text', '').strip():
            text += part['text'].strip() + '\n'
        elif part.get('type') == 'tool_use':
            text += '[' + str(part.get('name', '')).rsplit('__', 1)[-1] + ']\n'
    return text


class Agent:
    """One agent process; a reader thread turns its stream into events."""
    def __init__(self, argv, work, prompt):
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith('DNFT_')}
        self.events = queue.Queue()
        self.log = open(work / 'agent.log', 'wb')
        try:
            self.process = subprocess.Popen(argv, cwd=work, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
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
        for line in self.process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if type(event) is dict:
                self.events.put(event)
        self.events.put(None)

    def stop(self):
        for sign in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(self.process.pid, sign)
            except ProcessLookupError:
                break
            try:
                self.process.wait(KILL_WAIT)
                break
            except subprocess.TimeoutExpired:
                continue
        self.process.wait()
        self.process.stdout.close()
        self.log.close()


class Helper:
    def __init__(self, bridge, work, program='claude'):
        self.bridge, self.work, self.program = bridge, work, program
        self.conversation = self.session = None
        self.resume = False

    def answer(self, state):
        identity = state['id']
        prompt = self.bridge.prompt(identity, state['size'])
        self.bridge.send(f'panel_start {identity}')
        if state['conversation'] != self.conversation or self.session is None:
            self.conversation, self.session, self.resume = state['conversation'], str(uuid.uuid4()), False
        program = shutil.which(self.program)
        if program is None:
            self.bridge.text(identity, 'Claude Code was not found. Install it and sign in, then try again.\n')
            return self.bridge.retry(f'panel_end {identity} failed')
        try:
            agent = Agent(command(program, self.work, self.session, self.resume, os.environ.get('DNFT_PANEL_MODEL')),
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
            if result is not None and outcome != 'cancelled':
                self.resume = True  # The session exists even after an agent error.
                if result.get('is_error'):
                    self.bridge.text(identity, str(result.get('result') or 'The agent stopped with an error.') + '\n')
                else:
                    outcome = 'done'
            elif outcome != 'cancelled':
                self.session = None
                self.bridge.text(identity, f'The agent stopped unexpectedly. Details: {self.work / "agent.log"}\n')
            else:
                self.session = None  # An interrupted session may be incomplete.
        finally:
            agent.stop()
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
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return  # The running helper also serves a reopened tracker.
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


if __name__ == '__main__':
    argparse.ArgumentParser(description=__doc__, allow_abbrev=False).parse_args()
    try:
        serve()
    except ConfigError as error:
        sys.exit(str(error))
