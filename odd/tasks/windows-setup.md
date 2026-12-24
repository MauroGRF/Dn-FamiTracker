# Windows package with MCP setup

Objective: someone on Windows unzips a folder, runs `setup.bat` and controls the tracker from the agent they already use. Branch `feat/windows-setup`, stacked on `feat/agent-panel`. Delivery: ask-on-risk. Tests: `artifacts/mcp-venv/bin/python -m unittest discover -s tests -p <module>.py`, plus a Windows CI job.

## Specs

- S1. User: "windows primero"; "lo que si me interesaria es que por lo menos los mcps sean faciles de configurar quizas via scripts." The accepted plan: the person downloads a `.zip`, runs `setup.bat`, which prepares Python, creates the private configuration, detects the installed agents and asks which ones get the tracker; then opens the tracker from a shortcut and talks to their agent.
- S2. Setup copies each agent's configuration before changing it, and has an option to undo the registration.
- S3. The private connection key works on Windows and only the current user can read it (administrators and the system are out of reach of this protection).
- S4. An agent can open the tracker on Windows with `dnft_open`: read-only, one instance, confined modules, as on Linux.
- S5. First version: MCP only. The agent panel, audio render, analysis and oscilloscope are not offered on Windows.
- S6. Installation is checked automatically on GitHub's Windows; someone tries it on a real PC before it is published. Publishing needs the user's explicit permission.
- S7. The package carries the licenses, points to the exact source it was built from and says it is a modified, unofficial version.
- Linux behavior does not change.

Agents: Claude Code, Codex, OpenCode and Antigravity, each through its own `mcp add` command. Pi's documentation does not mention MCP, so it gets the generic snippet only (assumption: a Pi extension may read it).

## Tasks

- T1 | S3 | inline | done, Windows CI passed (L9) | Private configuration on Windows.
- T2 | S4, S5 | inline | done, Windows CI passed (L9) | Launcher, `dnft_open` and tool list on Windows.
- T3 | S1, S2 | inline | done, 8/8 plus the four real agent programs (L3) | `tools/dnft_setup.py` and `.bat` files.
- T4 | S1, S6, S7 | inline | written, Windows CI passed (L9) | Package builder with portable Python, CI job, guide.
- T5 | S1-S7 | delegated (high-risk items 2 and 5) | done, two blockers fixed and rechecked (L6, L7) | Independent verification.

## Log

L1. 2026-12-23 User verbatim: "windows primero, por que no hay integracion con llms de forma general? como opencode pi y codex? que raro que sea complejo. igual no hay problema. lo que si me interesaria es que por lo menos los mcps sean faciles de configurar quizas via scripts." Then, to the proposed first version (MCP plus `setup.bat`, no panel on Windows): "si, hazlo".
L2. 2026-12-23 Decisions: ship the official portable Python with the dependencies installed, so nothing is downloaded or installed on the user's PC; keep the key in the user's local application data, outside the unzipped folder; register through each agent's own command instead of editing its files.
L3. 2026-12-23 Evidence before CI. A trial package ran in a separate Wine prefix: setup, both start files, read, refused edit, edit, single instance, dnft_open and a tracker that outlives the agent, 20/20 checks. Setup tests 8/8 on Linux and Wine. The real Claude Code, Codex, OpenCode and Antigravity programs were connected, connected again and disconnected in a throwaway home. Wine's icacls does nothing, so three checks of the shared-key rejection can only be decided on real Windows.
L4. 2026-12-23 Decision: some MCP clients end every program they started, which would close a tracker with unsaved work. dnft_open refuses there and asks the user to use start-tracker.bat. Which agents do this on Windows is unknown until tried on a real PC. OpenCode has no remove command: its JSON is edited after a copy, and a file with comments is left to the person.
L5. 2026-12-23 User chose the public fork over a private repository, verbatim: "no busco cobrar, subelo al fork publico ya que xD vendere la salida y ya." Pushed as `feat/windows-setup`; run 51497977704 on da89e05d was replaced by the fixes below.
L6. 2026-12-23 Independent verifier: two blockers. A Windows-only test shared the key file and then expected to reuse it, so CI could not pass; removing OpenCode replaced a linked settings file while reporting success. Both fixed with tests. Also fixed: a tracker that an outer job would still close, a failed reconnection that dropped the working entry, one agent's unreadable settings stopping the others, an ignored tasklist failure, and the message when another program holds the port. Setup 11/11 on Linux; Windows tests 9/9 plus one skipped and 20/20 end-to-end checks in Wine. Wine does not report job limits, so the nested job case needs the Windows runner.
L7. 2026-12-23 Recheck: both blockers fixed. Two of its minor findings fixed too: a failed reconnection no longer drops the entry for other reasons, and a stalled start by hand is reported. Remaining limit: only the nearest job is examined. Run 51499371367 on 37c0da0d, first real Windows: all builds passed; key and nested job tests 10/10, setup 11 with one POSIX-only skip, end-to-end check stopped at start-tracker.bat, whose pause hid the error code. Fixed.
L8. 2026-12-24 Run 51502465727 on 08a3c8c1: 16 end-to-end checks passed on real Windows, including the edit. dnft_open then refused to open the tracker because it would close with the agent. The check now reports the job limits of the runner and, when the runner itself forbids leaving, repeats that part from a process started outside it.
L9. 2026-12-24 Run 51503997809 on d3a41dd9: success. All builds, the key and nested job tests 10/10, setup 11 with one POSIX-only skip, and every end-to-end check on real Windows. The earlier refusal came from the runner: its job does not let programs leave. Started outside that job, the agent opened the tracker, read only, and it stayed open after the agent closed. Pending: a person on a real PC with real agents, then the user's decision about a release.
