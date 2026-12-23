#!/usr/bin/env python3
"""Open the candidate read-only by default, with explicit child-only write opt-in."""
import argparse
import os
from pathlib import Path

from dnft_bridge_config import bridge_environment, load_config
import dnft_agent_panel
import dnft_media


REPO = Path(__file__).resolve().parents[1]
EXE = REPO / 'artifacts/agent-panel-build/8e27873b/candidate/app/Dn-FamiTracker.exe'


def tracker_environment(config, *, allow_write=False):
    """Build the tracker's environment; inherited bridge settings never leak into it."""
    bridge_keys = {'DNFT_BRIDGE_PORT', 'DNFT_BRIDGE_TOKEN', 'DNFT_BRIDGE_ALLOW_WRITE', dnft_media.MEDIA_FLAG}
    base = {key: value for key, value in os.environ.items() if key.upper() not in bridge_keys}
    env = bridge_environment(config, base)
    if allow_write:
        env['DNFT_BRIDGE_ALLOW_WRITE'] = '1'
    # WAV renders never modify the song, so the fixed media root is set in both modes.
    media_root = dnft_media.root()
    try:
        media_root.mkdir(parents=True, exist_ok=True)
        env[dnft_media.MEDIA_FLAG] = dnft_media.wine_path(media_root)
    except OSError:
        pass  # The tracker still opens; renders answer media_unavailable.
    return env


def main():
    parser = argparse.ArgumentParser(description='Open agent-panel candidate 8e27873b read-only by default.',
                                     allow_abbrev=False)
    parser.add_argument('--allow-write', action='store_true',
                        help='Permit writes in the child native environment only (default: read-only).')
    args = parser.parse_args()
    config = load_config(REPO / '.dnft-private/bridge.json', create=False)
    dnft_agent_panel.launch()  # Idle until the user sends a prompt from the panel.
    os.execvpe('wine', ['wine', str(EXE)], tracker_environment(config, allow_write=args.allow_write))


if __name__ == '__main__':
    main()
