#!/usr/bin/env python3
"""Open the candidate read-only by default, with explicit child-only write opt-in."""
import argparse
import os
from pathlib import Path

from dnft_bridge_config import bridge_environment, load_config
import dnft_media


def main():
    parser = argparse.ArgumentParser(description='Open audio-render candidate 340a576b read-only by default.',
                                     allow_abbrev=False)
    parser.add_argument('--allow-write', action='store_true',
                        help='Permit writes in the child native environment only (default: read-only).')
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    config = load_config(repo / '.dnft-private/bridge.json', create=False)
    bridge_keys = {'DNFT_BRIDGE_PORT', 'DNFT_BRIDGE_TOKEN', 'DNFT_BRIDGE_ALLOW_WRITE', dnft_media.MEDIA_FLAG}
    base = {key: value for key, value in os.environ.items() if key.upper() not in bridge_keys}
    env = bridge_environment(config, base)
    if args.allow_write:
        env['DNFT_BRIDGE_ALLOW_WRITE'] = '1'
    # WAV renders never modify the song, so the fixed media root is set in both modes.
    media_root = dnft_media.root()
    try:
        media_root.mkdir(parents=True, exist_ok=True)
        env[dnft_media.MEDIA_FLAG] = dnft_media.wine_path(media_root)
    except OSError:
        pass  # The tracker still opens; renders answer media_unavailable.
    exe = repo / 'artifacts/mcp-audio-render/340a576b/candidate/app/Dn-FamiTracker.exe'
    os.execvpe('wine', ['wine', str(exe)], env)


if __name__ == '__main__':
    main()
