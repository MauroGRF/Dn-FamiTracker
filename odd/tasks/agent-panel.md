# Agent panel inside the tracker
A chat panel in Dn-FamiTracker that sends prompts to the user's installed agent, which works on the open song through the existing MCP tools.
Branch: `feat/agent-panel` on top of `feat/mcp-noise-value`. Delivery: ask-on-risk; same native build as the noise value. Test runner: `artifacts/mcp-venv/bin/python -m unittest discover -s tests -p <module>`.

## Specs
S1. User: "lo que sera el propio GUI agentico para prompts". A panel inside the tracker to write prompts and read the agent's answers.
S2. Architecture A, accepted by the user on 2026-12-23 ("si"): the panel is only a chat; a process on Linux runs the installed agent and touches the tracker through the MCP. The tracker holds no provider credentials and makes no Internet request for this.
S3. The agent gets only the tracker's MCP tools: no shell, file or web tools. An agent that cannot be limited this way (Codex) runs without write access to the user's files; the user accepts that it may read and send content to its provider (L9). Song edits still need the tracker opened with editing enabled by the user.
S4. The user can stop a running request and start a new conversation. A vanished helper never leaves the panel waiting forever.
S5. User: "poder cambiar entre llms tambein es viable. no quiero depender solo de claude"; "y antigravity y pi tmb". The panel offers the installed agents.
S6. User: "el panel es poco intuitivo en cuanto a diseño"; accepted direction: two labelled areas, who is speaking, readable activity, visible state, resizable window that keeps the scroll position.
S7. User: "lo del consumo si suena algo critico". Global user instructions are not resent with every panel request.
Assumptions (not requested, open to change): the panel is a separate window opened from the Module menu; conversations are not stored in the module; the launchers start the helper, which spends nothing until a prompt is sent.

## Tasks
- T1 | S1, S2, S4 | inline | done, 11/11 | Portable panel session (`Source/LocalAgentPanel.h`), bridge verbs, native tests, protocol docs.
- T2 | S2, S3, S4 | inline | done, 16/16 plus a real agent run (L3, L4) | Helper `tools/dnft_agent_panel.py`, launcher start, tests, guide.
- T3 | S1, S4 | inline | done, built by CI (L5) | MFC dialog, menu entry, project registration.
- T4 | S1-S4 | build done, live acceptance pending | Windows build and live acceptance together with the noise value.
- T5 | S5, S7 | inline | done, native 15/15, helper 21/21, both real agents (L9, L11) | Agent selection; Claude Code and Codex adapters.
- T6 | S6 | inline | code done, type-checked with MinGW and an MFC stub | Window redesign.
- T7 | S5 | pending | Antigravity, OpenCode and Pi adapters, each after its confinement is checked.

## Log
L1. 2026-12-23 User verbatim: "mientras tanto, empecemos con el noise por canal y GUI agentico". Then, to "¿Vamos con la A?": "si".
L2. 2026-12-23 Premise check: headless Claude Code with `--restricted --tools "" --strict-mcp-config` answered a status question about the live tracker in 4.6 s with 29 tools, all from this MCP server, cost about USD 0.003.
L3. 2026-12-23 Evidence: full suite by module, 420 tests OK; frame_batch_compat PASS. Real Claude Code (haiku) through the helper and a simulated panel, against the live tracker, two read-only prompts: 5.4 s and 3.8 s, conversation kept, no access to dnft_open or files. The window itself needs the Windows build. Risk item 2 (starts an agent process and defines its permissions): independent verifier requested.
L4. 2026-12-23 Independent verifier: S1-S3 pass, S4 fail with three blockers: a queued prompt was never released without a helper; a tracker reopened soon after closing could lose its helper; a reopened tracker could continue the previous conversation. All fixed with tests (RED first), plus: process group always killed, output held open by a child, SIGTERM to the helper, sessions reused after an interruption, nested Claude Code environment, malformed events, text of a left conversation, focus on a disabled Stop button. Native 11/11, helper 16/16, frame_batch_compat PASS. The full run caught `<random>` in a shared header conflicting with the Windows `min` macro; removed, and the three affected modules pass. Real agent run repeated: no CLAUDE.md instructions reach it.
Open: characters outside the Windows ANSI code page may be lost when typed; new text moves the selection and scroll position; allocation failure in a panel verb propagates as in the other non-batch verbs; MSVC build and real window pending (T4).
L5. 2026-12-23 Verifier recheck: the three blockers are fixed under real time limits, no new defect. Pushed to the user's fork with their authorization. CI run 51398657977 on 8e27873b: success, all 8 Windows builds plus cc65 and portable checks. x64 Release installed (exe SHA256 9aa282dcb32a1fbc9ef44d4b2a64087a18070d6a9c303f1cd32900f9176b0615) and launchers retargeted. Next: live acceptance of the panel and the noise value on a disposable module.
L6. 2026-12-23 Live, build 8e27873b under Wine: the panel answered with correct accents and frame count. The Noise cell of a new module reads back note 10, octave 1, volume 8 (noise 5-#). Pending: undo, Stop, New conversation, module file unchanged at the end.
L7. 2026-12-23 User verbatim: "el panel es poco intuitivo en cuanto a diseño". "poder cambiar entre llms tambein es viable. no quiero depender solo de claude ajaja. pero si respondio y resolvio." "y antigravity y pi tmb". This replaces the Claude-only assumption; redesign and agent selection become the next tasks once S3 is settled per agent.
L8. 2026-12-23 Agent trials, one restricted prompt each, without a connection to the song:
- Codex 0.169.0: calls the MCP tools. Shell disabled and sandbox read-only, but exec, apply_patch, image generation, subagents and dnft_open stay listed, and the user's global instructions load (131k input tokens).
- OpenCode 2.1.4: its default model answered 403, subscription ended. Confinement not tested.
- Antigravity CLI 1.5.9: installed. Documented allow/deny rules cover MCP tools per server, and --settings is per session; not run.
- Pi: not on PATH. Its README and usage guide do not mention MCP; it would probably need an extension.
L9. 2026-12-23 User verbatim: "esta bien no importa que mande ese contenido a openai. lo del consumo si suena algo critico x,d". Cause: Codex resends the 107 KB global AGENTS.md on every turn and has no setting to skip it. In a bubblewrap namespace without it and with unused features off, a minimal request went from 131485 to 10410 input tokens; real panel questions used 10727 and 14747. The namespace also hides the home folder, so Codex could not read a file there. AGENTS.md, auth.json and config.toml unchanged by hash.
L10. 2026-12-23 Evidence for T5 and T6: 435 tests by module; one MCP start timed out while Wine was also starting and its module passed alone (10/10). frame_batch_compat PASS. The dialog template was rendered in a private Wine prefix and reviewed; resizing and scrolling need the real build. Risk item 2 (agent permissions): independent verifier requested for the Codex sandbox.
L11. 2026-12-23 Independent verifier: two blockers. The Codex sandbox still reached the Docker, D-Bus and systemd user sockets under /run, and an npm installation under the home folder was offered but always failed. Fixed with tests (RED first): /run and other drives are hidden, Codex is offered only if it starts inside the sandbox, and its settings, hooks, rules, skills and plugins are read-only there. Also fixed: linked AGENTS.md, missing Codex folder, an agent withdrawn while answering, lost activity messages, name limit. Native 15/15, helper 21/21; both real agents answered again (Codex 10578 and 14448 input tokens). The full suite was not repeated after these fixes.
L12. 2026-12-23 Recheck of the L11 fixes: clean, Docker and the user services are unreachable from the sandbox. Known limit: the network is shared, so abstract X11 sockets still accept a connection; whether X11 authorizes it was not tested. User verbatim on publishing the branch to their fork: "si, sube".
