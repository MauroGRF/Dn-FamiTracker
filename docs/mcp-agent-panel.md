# Agent panel

**Module > Agent Panel** opens a chat window inside the tracker. Write a request, press **Send** (or Enter; Ctrl+Enter adds a line), and your own Claude Code or Codex reads or edits the open song.

## Use it

1. Install Claude Code or Codex and sign in once from a terminal. Codex also needs `bwrap` (bubblewrap).
2. Open the tracker with `python3 tools/open_tracker_readonly.py`. Add `--allow-write` to let the agent edit the song.
3. Open **Module > Agent Panel** and wait for **Ready**. If you have both agents, choose one in **Agent**; the tracker remembers it. Each agent has its own conversation, so changing it starts without the earlier context.

| Status | Meaning |
|---|---|
| Ready | The agent is available. The same line shows **Editing enabled** or **Read-only** |
| Thinking, Reading the song, Editing the song, Working with audio | What the agent is doing now |
| No agent found | Install Claude Code or Codex, then reopen the tracker |
| Not connected | Run `artifacts/mcp-venv/bin/python tools/dnft_agent_panel.py`, or reopen the tracker with the launcher |
| Not available | The tracker was opened without the launcher |

**Stop** ends the current request; edits already made stay and can be undone with Ctrl+Z. **New conversation** clears the window and starts without the earlier context. After a stopped or failed request, the next message also starts without it. Closing the window only hides it. The conversation is not stored in the module. The agent keeps its own session history on your computer.

## What the agent can do

- Claude Code gets only this project's MCP tools: no terminal, file, web, plugin or user-settings access, and it cannot open another tracker.
- Codex keeps a few tools of its own that cannot be turned off, so it runs in a sandbox: your home folder is hidden except its own folder and this project, system services such as Docker and D-Bus and other drives are not reachable, and it can write only to its folder (not its settings, rules, hooks, skills or plugins), the panel's work folder and the audio job folder. The network is shared, so the X11 display socket may still be reachable. Its terminal and web search are off. Your global `AGENTS.md` is left out, which keeps each request small.
- It cannot edit unless you opened the tracker with editing enabled, and it cannot save the module.
- The tracker stores no provider credentials and contacts no provider. The helper (`tools/dnft_agent_panel.py`) runs the agent under your account, so requests count against your plan, or your API key if you configured one. Nothing is spent until you press Send.
- Your request and the song data the agent reads are sent to the agent's provider (Anthropic or OpenAI), as in any session with it.

`DNFT_PANEL_MODEL` and `DNFT_PANEL_CODEX_MODEL` select the model of Claude Code and Codex. If a request fails, see `artifacts/agent-panel/agent.log`.

## Bridge verbs

One helper polls the authenticated local bridge. IDs and offsets are canonical decimals; hexadecimal is lowercase.

| Request | Success fields besides `ok` and `protocol` |
|---|---|
| `panel_poll` | `state` (`idle`, `queued`, `running`), `id`, `size` (prompt bytes), `cancel`, `conversation`, `instance` (differs between tracker launches), `agent` (position in the last `panel_agents`) |
| `panel_agents HEX` | `count`; offered agent names, one per line, up to 80 bytes. The choice follows the name; a queued prompt for a missing agent ends |
| `panel_read ID OFFSET` | `id`, `offset`, `data` (up to 800 bytes, hexadecimal), `next` or null |
| `panel_start ID` | `id`; claims the queued prompt once |
| `panel_activity ID HEX` | `id`; up to 64 bytes for the status line |
| `panel_text ID HEX` | `id`; appends up to 4096 bytes of UTF-8 text without control characters other than tab and line feed |
| `panel_end ID done\|failed\|cancelled` | `id` |

A message for an old request, or out of order, returns `conflict`. If the helper does not poll for 300 timer ticks (about 15 seconds), the panel ends a queued or running request. After **New conversation**, the rest of the old answer is accepted but not shown. These verbs never touch the document and work without a loaded module.
