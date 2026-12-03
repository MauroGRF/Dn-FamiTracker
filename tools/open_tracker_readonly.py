#!/usr/bin/env python3
"""Open the candidate read-only by default, with explicit child-only write opt-in."""
import argparse
import os
from pathlib import Path

from dnft_bridge_config import bridge_environment, load_config


def main():
    parser = argparse.ArgumentParser(description='Open structural frame-batch candidate 8388aaf6 read-only by default.',
                                     allow_abbrev=False)
    parser.add_argument('--allow-write', action='store_true',
                        help='Permit writes in the child native environment only (default: read-only).')
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    config = load_config(repo / '.dnft-private/bridge.json', create=False)
    bridge_keys = {'DNFT_BRIDGE_PORT', 'DNFT_BRIDGE_TOKEN', 'DNFT_BRIDGE_ALLOW_WRITE'}
    base = {key: value for key, value in os.environ.items() if key.upper() not in bridge_keys}
    env = bridge_environment(config, base)
    if args.allow_write:
        env['DNFT_BRIDGE_ALLOW_WRITE'] = '1'
    exe = repo / 'artifacts/mcp-frame-batches/8388aaf6/candidate/app/Dn-FamiTracker.exe'
    os.execvpe('wine', ['wine', str(exe)], env)


if __name__ == '__main__':
    main()
