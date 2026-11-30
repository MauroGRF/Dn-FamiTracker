# Private bridge configuration

The project tools share `.dnft-private/bridge.json`. This directory is ignored by Git; do not commit, paste or log its contents.

The JSON object has exactly two fields: `port` (an integer from 1024 to 65535) and `token` (32–128 lowercase hexadecimal characters). First creation generates a 64-character token and chooses a free loopback port. These values are then reused, not rotated on every launch.

On Linux, the final directory must belong to the current user with mode `0700`; the file must be a regular file owned by that user with mode `0600`. Symlinks, duplicate fields, malformed data and files over 4096 bytes are rejected. Existing invalid files are not overwritten or silently repaired.

The configuration loader publishes a fully written file exclusively, so concurrent creators reuse the winner rather than truncate it. Loading an existing configuration never writes it. Configuration errors use a fixed message, not file contents.

The file protects credentials from other local accounts, not from processes running as its owner or from privileged administrators. Its presence does not enable a tracker started without the bridge environment: use the project launcher to start the editor. See [MCP access](mcp-access.md) for the client workflow.
