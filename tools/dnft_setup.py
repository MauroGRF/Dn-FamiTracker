"""Connect the agents installed on this computer to Dn-FamiTracker, or disconnect them.

setup.bat and remove.bat run this file in the Windows package. Each agent is
configured through its own "mcp add" command; its settings are copied first.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from dnft_bridge_config import DEFAULT_CONFIG, ConfigError, load_config

NAME = 'dn-famitracker'
SERVER = Path(__file__).resolve().with_name('dnft_mcp.py')
TIMEOUT = 90
SHELL_CHARACTERS = '%&^!<>|"'  # Agents installed through npm start from a .cmd file, which would interpret these.


def folder(variable, default):
    return Path(os.environ.get(variable) or Path.home() / default)


class Agent:
    def __init__(self, key, title, program, settings, add, remove):
        self.key, self.title, self.program = key, title, program
        self.settings, self.add, self.remove = settings, add, remove

    def files(self):
        return [path for path in self.settings() if path.is_file()]

    def connected(self):
        entry = rf'"{NAME}"\s*:|\[mcp_servers\."?{NAME}"?\]'  # JSON or TOML.
        return any(re.search(entry, path.read_text('utf-8', 'replace')) for path in self.files())


AGENTS = (
    Agent('claude', 'Claude Code', 'claude',
          lambda: [Path(os.environ.get('CLAUDE_CONFIG_DIR') or Path.home()) / '.claude.json'],
          ['mcp', 'add', '--scope', 'user', NAME, '--'], ['mcp', 'remove', '--scope', 'user', NAME]),
    Agent('codex', 'Codex', 'codex', lambda: [folder('CODEX_HOME', '.codex') / 'config.toml'],
          ['mcp', 'add', NAME, '--'], ['mcp', 'remove', NAME]),
    Agent('opencode', 'OpenCode', 'opencode',
          lambda: [folder('XDG_CONFIG_HOME', '.config') / 'opencode' / name for name in ('opencode.jsonc', 'opencode.json')],
          ['mcp', 'add', '--global', NAME, '--'], None),
    Agent('antigravity', 'Antigravity', 'agy', lambda: [Path.home() / '.gemini/config/mcp_config.json'],
          ['mcp', 'add', NAME, '--'], ['mcp', 'remove', NAME]),
)


def server_command():
    return [sys.executable, str(SERVER), '--config', str(DEFAULT_CONFIG)]


def run(agent, arguments):
    """Run the agent's own command away from any project; it can never wait for an answer."""
    try:
        done = subprocess.run([shutil.which(agent.program), *arguments], cwd=Path.home(), stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, type(error).__name__
    return done.returncode == 0, done.stdout.decode('utf-8', 'replace').strip()


def backup(agent):
    """Copy the settings next to the original, where they stay as private as before."""
    copies = []
    for path in agent.files():
        copy = path.with_name(f'{path.name}.before-{NAME}-{time.strftime("%Y%m%d-%H%M%S")}')
        shutil.copy2(path, copy)
        copies.append(copy)
    return copies


def report(agent, copies, problem=None, detail=''):
    print(f'  {agent.title}: {problem or "done"}')
    if problem and detail:
        print('    ' + detail.replace('\n', '\n    ')[-600:])
    for copy in copies:
        print(f'    Previous settings: {copy}')
    return problem is None


def connect(agent):
    copies = backup(agent)
    ok, detail = run(agent, agent.add + server_command())
    if not ok and 'exist' in detail.lower() and agent.connected() and agent.remove:
        # Claude Code refuses to replace an entry, such as one from an older folder.
        if run(agent, agent.remove)[0]:
            ok, detail = run(agent, agent.add + server_command())
    if not (ok and agent.connected()):
        return report(agent, copies, 'could not be connected', detail)
    return report(agent, copies)


def disconnect(agent):
    if not agent.connected():
        return report(agent, [])
    copies = backup(agent)
    if agent.remove:
        _, detail = run(agent, agent.remove)
    else:
        detail = remove_from_json(agent)
    if agent.connected():
        return report(agent, copies, f'remove the "{NAME}" entry by hand from {agent.files()[0]}', detail)
    return report(agent, copies)


def remove_from_json(agent):
    """OpenCode has no remove command. A file with comments is left for the person to edit."""
    for path in agent.files():
        try:
            data = json.loads(path.read_text('utf-8'))
            servers = data['mcp'].get('servers', data['mcp'])
            del servers[NAME]
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        path = path.resolve()  # Keep a link in place and change the file it points to.
        temporary = path.with_name(path.name + '.tmp')
        temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', 'utf-8')
        shutil.copymode(path, temporary)
        os.replace(temporary, path)
    return ''


def attempt(action, agent):
    """One agent's unreadable settings must not stop the others."""
    try:
        return action(agent)
    except OSError as error:
        return report(agent, [], 'its settings could not be copied or changed', str(error))


def confirmed(question):
    while True:
        try:
            answer = input(f'{question} [y/n] ').strip().lower()
        except EOFError:
            return False
        if answer in ('y', 'yes', 'n', 'no'):
            return answer.startswith('y')


def choose(found, arguments):
    if arguments.agents is not None:
        return [agent for agent in found if agent.key in arguments.agents]
    verb = 'Disconnect' if arguments.remove else 'Connect'
    return [agent for agent in found if arguments.yes or confirmed(f'{verb} {agent.title}?')]


def agent_list(text):
    keys = [key for key in text.split(',') if key]
    if unknown := set(keys) - {agent.key for agent in AGENTS}:
        raise argparse.ArgumentTypeError(f'unknown agent: {", ".join(sorted(unknown))}')
    return keys


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--remove', action='store_true', help='disconnect the agents instead')
    parser.add_argument('--agents', type=agent_list, metavar='LIST',
                        help='comma-separated, without asking: ' + ', '.join(agent.key for agent in AGENTS))
    parser.add_argument('--yes', action='store_true', help='all the agents found, without asking')
    arguments = parser.parse_args()
    if not arguments.remove:
        if unsafe := sorted(set(' '.join(server_command())) & set(SHELL_CHARACTERS)):
            print(f'Move this folder to a path without {" ".join(unsafe)} and run setup again.', file=sys.stderr)
            return 1
        check = subprocess.run([sys.executable, str(SERVER), '--help'], stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if check.returncode:
            print('The connection program does not start:\n' + check.stderr.decode('utf-8', 'replace')[-600:],
                  file=sys.stderr)
            return 1
        try:
            load_config(create=True)
        except ConfigError:
            print(f'The private key could not be created or is not private: {DEFAULT_CONFIG}', file=sys.stderr)
            return 1
    found = [agent for agent in AGENTS if shutil.which(agent.program)]
    missing = [agent.title for agent in AGENTS if agent not in found]
    if missing:
        print('Not found on this computer:', ', '.join(missing))
    if arguments.agents and (absent := set(arguments.agents) - {agent.key for agent in found}):
        print('Not installed:', ', '.join(sorted(absent)), file=sys.stderr)
        return 1
    chosen = choose(found, arguments)
    results = [attempt(disconnect if arguments.remove else connect, agent) for agent in chosen]
    if arguments.remove:
        print(f'The connection key stays in {DEFAULT_CONFIG.parent}; delete that folder if you no longer need it.')
    else:
        print('\nFor any other agent that supports MCP, add this local (stdio) server:\n' +
              json.dumps({'mcpServers': {NAME: {'command': server_command()[0], 'args': server_command()[1:]}}},
                         indent=2))
        print('\nRestart the agents you connected. Run setup again if you move this folder.')
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.exit(main())
