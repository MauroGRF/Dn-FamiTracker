# Native opt-in: change one existing pitch

The bridge, bounded Python probe and MCP adapter now expose a **read-only edit context** and a separate **single-cell pitch operation**. Writes are closed by default, even with a valid bridge token. The launcher provides independent tracker-only startup opt-in. The launcher flag alone does not establish that a tracker binary supports writes: **the older default `54d8c73e` binary is not a write-capable build**. The `e79ddb52` candidate passed all nine Windows CI jobs. Basic MCP pitch edits and native undo have now been observed on user-authorized disposable copies in the normal desktop Wine environment. Full redo/load/structural acceptance remains pending. Never target a user's document without explicit authorization.

## Working desktop launch and observed manual checks

Save the disposable copy and close the previous tracker normally before relaunching. From the repository root:

```sh
# Read-only bridge; preserve the normal desktop/audio environment.
python3 tools/open_tracker_readonly.py

# Explicit opt-in, only for an authorized disposable copy.
python3 tools/open_tracker_readonly.py --allow-write
```

This helper reuses `.dnft-private/bridge.json` with `create=False`; it neither creates nor prints credentials. It removes inherited bridge port/token/write keys case-insensitively, then supplies the existing credentials and, only with the flag, exact write permission to the native execution environment. It does not override `HOME`, XDG variables, audio settings or `WINEPREFIX`. The project MCP registration uses the same config path. Every credential holder can write while the native gate is enabled; close and relaunch without the flag to disable it.

**Do not use `manual_pitch_startup.sh` for this workflow.** It is a historical startup diagnostic with a new prefix, separate HOME/XDG directories, muted volume and no MCP connection setup. Its generated registry no longer disables Wine audio drivers, but it does not reproduce the working desktop environment. The automated isolated controller cycle remains stopped; these manual results do not retroactively pass it.

| Human-assisted observation | Actual evidence |
|---|---|
| Connection and document status | MCP ping/pong; loaded document, initially unmodified, 1 track, 5 channels, 11 frames, 64 rows, tempo 150 / speed 3 |
| Read-only and explicit write startup | `dnft_edit_context.write_enabled` observed false, then true after a user-controlled relaunch with `--allow-write` |
| Existing-song cell, track/channel/pattern/row `0/0/0/0` | C-1 to C#1; readback preserved instrument `06`, volume `0F` and all four nonzero/empty effect slots exactly |
| User-created document and seeded notes | New document identity observed; C-3 to C#3 at `0/0/0/0`, instrument `01`; readback changed only the note byte |
| Explicit row `0A` in that document | D-3 to D#3 at `0/0/0/10`; readback changed only the note byte |
| Native undo | User reverted the row `0A` action; MCP readback in the same document restored all 12 bytes exactly: `030301100000000000000000` |

These are real manual desktop observations, not the failed isolated-fixture runs. Redo, conflict/no-op/rejection behavior in the native GUI, dirty-baseline structural sequences and replacement/load coverage remain unverified natively. Creation of notes/effects or song structure is not implemented. The broader pattern/structure scope is only a proposal.

## Safe workflow

1. On a rebuilt executable, read `edit_context` for an explicit zero-based **track, channel, pattern, row**. No selection is changed.
2. Retain the returned document identity and **complete raw cell**, and inspect `frames`. A pattern edit affects every frame referencing that pattern in that track/channel; an empty list means no frame currently references it.
3. Only in an authorized disposable module, submit one `set_pitch` with that identity, raw expected cell and new note/octave. A context is a snapshot, **not a reservation**.
4. Check `changed`, `before` and `after`. If the reply is lost, truncated, invalid, or `outcome_unknown`, **do not retry automatically**. Inspect the cell and native history; readback alone cannot identify who made a change.

There is no pitch insertion, deletion, batch, instrument, volume, effect or special-note editing. Only existing notes 1–12/octaves 0–7 on the explicit tonal-channel whitelist can be changed. Noise, DPCM, MMC5 PCM voice and unknown channel types are rejected even if their bytes resemble a pitch. All instrument/volume bytes and all four effect ID/parameter pairs, including hidden/unusual values, are retained exactly.

## Startup permission and credential limit

| Setting | Native behavior |
|---|---|
| `DNFT_BRIDGE_ALLOW_WRITE` absent | Read-only |
| Exact ASCII `1` | Enable pitch writes for this process |
| Any other value, including empty, `0`, `true`, `01`, whitespace or oversized input | Read-only; existing read operations remain available |
| Missing both port/token, even with write flag | Bridge stays disabled |
| Partial/invalid port/token, socket/timer failure | Existing disabled/warning behavior unchanged |

The flag is read once at native bridge startup, not per request, and is not saved in application settings. Authentication and write permission are independent. **Everyone holding this bridge credential gains write ability while native opt-in is enabled**; there is no per-client role, approval prompt or credential rotation. Loopback/token protection is not isolation from other processes under a compromised local account.

### Launcher usage (T2)

Normal launches remain read-only, even if the calling shell already exports `DNFT_BRIDGE_ALLOW_WRITE=1`:

```sh
./PROBAR-MCP.sh --tracker /path/to/bridge-enabled/Dn-FamiTracker.exe -- your-client
```

Only for a separately authorized disposable-module session, opt in explicitly:

```sh
./PROBAR-MCP.sh --tracker /path/to/write-capable/Dn-FamiTracker.exe --allow-write -- your-client
```

Omit `-- your-client` to open the usual interactive `$SHELL`. `--allow-write` is a boolean switch (not `--allow-write=1`) and must precede the client separator `--`. See `./PROBAR-MCP.sh --help`.

The launcher removes inherited `DNFT_BRIDGE_ALLOW_WRITE` values from its shared environment. A separate tracker-only copy gets exact `1` only when `--allow-write` is present. Readiness probes, the real SDK/MCP self-check, and the selected client or interactive shell receive **no such variable**, with or without the switch. Port/token loading, validation and reuse are unchanged; permission is never written to private credential JSON or global settings.

**This is not per-client authorization.** Clients still hold the shared bridge credential, so every holder can write while the native gate is enabled, despite not receiving the environment flag. Relaunch the tracker without opt-in to close that gate; changing a client's environment cannot revoke it in an already running tracker. The launcher never kills an existing editor. Close editors normally and preserve unsaved work.

Older/read-only binaries may ignore the flag or lack the edit operations. Successful ping/status self-checks only establish read compatibility, **not write capability**; read `dnft_edit_context.write_enabled` on the explicitly selected CI-built candidate. Windows compilation passed and basic manual desktop edit/undo was observed; full redo/load/structural acceptance remains unverified. These launcher examples enable startup permission only; they do not perform a write.

## MCP tools and bounded probe (T3 implemented)

The original eleven tools retain their names, arguments, annotations, errors and response fields. Two new tools are discovered without loading credentials/configuration:

| Tool | Required arguments (no defaults/extras) | Annotations |
|---|---|---|
| `dnft_edit_context` | `track` 0–63, `channel` 0–27, `pattern` 0–255, `row` 0–255 | read-only, idempotent, non-destructive, closed-world |
| `dnft_set_pitch` | Same address plus `document_id`, `expected_cell`, `note` 1–12, `octave` 0–7 | **writing**, **not idempotent**, non-destructive (reversible), closed-world |

Every numeric argument is a required JSON **integer** with the stated minimum/maximum. Booleans, strings, floats, nulls, missing fields and extra fields are rejected **before SDK coercion, configuration or transport**. `document_id` has JSON Schema `type:string, pattern:^[0-9a-f]{32}$`; `expected_cell` has `type:string, pattern:^[0-9a-f]{24}$`. Address minima are 0, note minimum is 1. Runtime validation forbids all extras even if a client ignores the advertised property list. There are no force/overwrite, batch, selection, cursor, caller permission or preview-token arguments. Native applicability decides whether the *stored* pitch is writable; arbitrary expected raw bytes are not normalized or rejected as non-tonal by Python.

### Read, inspect, then explicitly write once

On an authorized disposable module in the explicitly selected CI-built executable, once isolation prerequisites are satisfied:

```json
{"name":"dnft_edit_context","arguments":{"track":0,"channel":0,"pattern":0,"row":0}}
```

The MCP context retains the native envelope (`ok`, `protocol`, `document_id`, explicit address, `write_enabled`, `frames`), but replaces native `cell` hex with:

```json
{"expected_cell":"0103fffe00ff01fe02fdfffc","cell":{"raw":"0103fffe00ff01fe02fdfffc","note":1,"octave":3,"instrument":255,"volume":254,"effects":[{"id":0,"param":255},{"id":1,"param":254},{"id":2,"param":253},{"id":255,"param":252}]}}
```

`expected_cell` is the opaque copy-back input. `cell.raw` is the same encoding; the decoded unsigned byte fields are a human-readable preview, not write fields. Effects have numeric `id` and `param` only: no effect letters or interpretation. All four slots and unusual stored values are preserved. `frames` is the complete ascending unique list (0–255, at most 256); an empty list is valid. `write_enabled` must be a strict boolean. Non-tonal/special/blank context reads may succeed without permitting a write.

Only after inspecting that context, copy its actual identity and expected cell:

```json
{"name":"dnft_set_pitch","arguments":{"track":0,"channel":0,"pattern":0,"row":0,"document_id":"0123456789abcdef0123456789abcdef","expected_cell":"0103fffe00ff01fe02fdfffc","note":12,"octave":7}}
```

These hex values are **placeholders**, not values to use against a real document. A write never performs an automatic preview/read, reserves a cell, or repairs credentials. The result retains the native envelope and strict `changed` boolean; `before` and `after` are decoded objects of the same shape as `cell` above, including `raw`. Python validates identity/address equality, `before == expected_cell`, the exact requested pitch in `after`, all ten remaining raw bytes unchanged, and `changed == (before != after)` before reporting success. Unexpected native fields are filtered out, never exposed. There are no document paths/titles, configuration contents or raw subprocess diagnostics in MCP results.

The probe uses the same fixed positional grammar and bounds:

```sh
python3 tools/agent_bridge_probe.py edit_context 0 0 0 0
```

For an explicitly authorized fixture/disposable-module write only, `python3 tools/agent_bridge_probe.py set_pitch TRACK CHANNEL PATTERN ROW DOCUMENT_ID EXPECTED_CELL NOTE OCTAVE` accepts the values just read. It returns the **native** raw-hex schema below, not the MCP decoded schema. See `--help`. Credentials remain environment/config-only, never positional. `--port`, default `status`, existing verbs, exit codes, non-shell fixed subprocess argv, 256-byte requests, 2048-byte ASCII replies, three-second socket timeout and four-second adapter deadline remain bounded. The adapter exposes no listener and uses the existing config/probe transport.

### Errors: rejection versus unknown outcome

- Invalid new-tool arguments are local: `Invalid pitch arguments (local; not sent); use the explicit bounded address, lowercase hex identity/cell and note/octave.` Missing/unsafe config or invalid environment credentials on a write are prefixed `Pitch edit not sent.` They never dispatch a request. Config loading remains lazy on each valid call; discovery works with no config.
- A well-formed native `{"ok":false,"error":"CODE"}` for a known pre-mutation rejection maps to `Pitch edit rejected: CODE; no changes made.` Known codes are the table below except `outcome_unknown`. The error envelope must have exactly those two fields. Unknown codes or malformed envelopes never prove rejection.
- **Every could-have-applied failure** (timeout, lost/truncated/oversized/non-ASCII/malformed reply, address/identity/result mismatch, post-apply error or native `outcome_unknown`) returns exactly: **`Pitch edit outcome unknown. Re-read the cell and inspect native history; do not retry automatically.`** SDK tool-execution errors prepend `Error executing tool dnft_set_pitch: `.
- No write is automatically retried, read back for recovery, or inferred successful from later observations. Explicit re-reading is for human inspection only. Original read tools retain their existing unavailable/error messages.

The MCP/client environment is **not native permission**. Python never interprets a caller's flag as native enablement; the launcher's tracker-only copy controls startup permission. Every credential holder can still write when that gate is enabled.

## Wire contract, protocol 1

One request per TCP connection, unchanged 256-byte request and 2048-byte JSON-line reply limits:

```text
TOKEN\tedit_context TRACK CHANNEL PATTERN ROW\n
TOKEN\tset_pitch TRACK CHANNEL PATTERN ROW DOCUMENT_ID EXPECTED_CELL NOTE OCTAVE\n
```

`\t`/`\n` denote one actual tab/LF; all other separators are single ASCII spaces. There are exactly four context arguments or eight write arguments. No JSON request, quoting, optional fields or dependencies are added.

- Decimal fields are canonical ASCII integers 0–65535: no signs, leading zeroes except `0`, empty fields, booleans, floats, overflow, trailing whitespace or extra arguments.
- `DOCUMENT_ID` is exactly **32 lowercase hexadecimal characters**.
- `EXPECTED_CELL` is exactly **24 lowercase hexadecimal characters**, encoding these 12 unsigned raw bytes in order: `note, octave, instrument, volume, effect0_id, effect0_param, effect1_id, effect1_param, effect2_id, effect2_param, effect3_id, effect3_param`. It is not a memory-layout dump, and effect letters are not write inputs.
- Native valid address maxima are track 63, channel 27, pattern 255, row 255; actual document counts can be smaller. NOTE is 1–12 (C–B), OCTAVE 0–7. New pitch bounds and tonal-target rules are checked after syntax/authentication.
- At the longest 128-character token, the largest valid request is **216 bytes** including tab/LF: `128+1+9+8+2+2+3+3+32+24+2+1+1`. Even using five digits in all six decimal positions, the syntactic envelope is **233 bytes**, below the proposed 249-byte envelope and existing 256-byte ceiling.

Illustrative native command bodies (the bounded probe now accepts these verbs too):

```text
edit_context 0 0 0 0
set_pitch 0 0 0 0 0123456789abcdef0123456789abcdef 0103fffe00ff01fe02fdfffc 12 7
```

The identity and expected cell above are placeholders. Never manufacture them for a real document.

### Exact successful response schemas

All indices/note data are integers where represented numerically. Hex strings are lowercase. No paths, document titles or selection information are included.

**Context:**

```json
{"ok":true,"protocol":1,"document_id":"0123456789abcdef0123456789abcdef","track":0,"channel":0,"pattern":0,"row":0,"write_enabled":false,"cell":"0103fffe00ff01fe02fdfffc","frames":[0,3]}
```

`frames` contains **all** current references in ascending frame order, without pagination or truncation (at most 256 entries). The complete serialized reply is size-checked. Context can read non-tonal, special or unallocated blank cells without allocating pattern storage; reading a cell does not promise it is writable. Write capability appears here only, **not in old `status` fields**.

**Write, changed:**

```json
{"ok":true,"protocol":1,"document_id":"0123456789abcdef0123456789abcdef","track":0,"channel":0,"pattern":0,"row":0,"changed":true,"before":"0103fffe00ff01fe02fdfffc","after":"0c07fffe00ff01fe02fdfffc"}
```

A successful no-op has the identical schema, `changed:false`, and equal `before`/`after`. It requires the same successful identity/full-cell comparison as a changed write. It does not prepare history capacity, truncate redo, add an action, allocate pattern storage or mark the module modified.

### Error and unknown-result semantics

Errors have exactly `{"ok":false,"error":"CODE"}` followed by LF. Existing transport/read errors retain their shapes and behavior.

| Code | Meaning |
|---|---|
| `unauthorized` | Wrong token; command parsing/document callback not reached |
| `malformed` | Invalid syntax, hex, canonical decimal, overflow or arity; no document callback |
| `too_large` / `unknown_command` | Existing request bound/unknown verb behavior |
| `busy` / `not_loaded` | Document lock unavailable / no loaded document; no mutation |
| `write_disabled` | Authenticated write without native startup permission |
| `identity_failed` | No valid native identity; fail closed |
| `out_of_range` | Address outside current bounds, or new note/octave outside allowed pitch range |
| `conflict` | Identity or **any** expected raw byte differs from the current cell |
| `inapplicable` | Current cell is not a valid existing tonal pitch, or channel is not whitelisted |
| `allocation_failed` | Pre-mutation response/action allocation or history capacity preparation failed; no data/logical-history mutation |
| `snapshot_failed` | Read/serialization failed, including a context reply exceeding bounds |
| `outcome_unknown` | Recorded commit/readback/view update failed; do not interpret as rejection or retry |

For syntactically valid writes, permission precedes identity availability, address validation, identity equality, new-pitch bounds, nonallocating read, complete native-note equality, and tonal eligibility. Then the no-op check precedes all history changes. Authentication precedes command parsing (existing transport framing/size checks still precede authentication). The UI callback uses existing `LockDocument(0)` and RAII release, with no new threads or network waits.

## Identity, history and structural safety

### Identity is not an edit revision

Windows uses `CoCreateGuid` (explicit Ole32 linkage) to generate a fresh 128-bit/32-hex identity per document object and renew it at `DeleteContents`, the central SDI replacement hook. A failed replacement that reached this hook cannot reuse the previous identity. A failed open before replacement may retain the unchanged old document and identity. GUID generation failure clears identity rather than retaining a stale value.

Track addition/removal/reordering, channel rebinding/replacement/swapping and pattern-length changes also renew identity. Reads, saving, ordinary cell edits, cursor/frame navigation and frame reference edits do not rotate it. Reference lists are snapshots, not reserved bindings. Identity is not a path, pointer, restarting counter, secret, global edit revision or value-version log. **Changing a cell and changing it back (ABA) is not detected** by the full expected-before comparison.

### Dedicated explicit-address action

The new Action captures the document and exact pattern address plus complete before/after notes. All seven required virtuals are implemented; navigation-state methods are no-ops. Undo/redo use direct `ReadPatternNote`/`SetDataAtPattern` access and `UPDATE_PATTERN`, never `ReplaceNote`, selection-dependent note actions, frame lookup, cursor changes or `SelectTrack`.

- Use native **Ctrl+Z** for ordinary undo. Existing native global history is **64 entries**, not remote selective rollback. New edits truncate redo.
- Native `SelectTrack` **always resets undo, including selection of the same track**. No cross-track-switch history persistence is promised. An explicit edit to a nonselected track does not itself select it.
- Structural target changes must not silently retarget an action. A small shared UI-thread liveness token counts agent-action lifetimes, including redo entries. Structural changes mark it stale only when agent actions exist. Before AddAction/pop/execute, the frame clears affected history; stale undo returns **before** the old modified-flag bookkeeping. History inspection/menu paths do not expose stale actions as available.
- Destructors only decrement shared token state. They never call a destroyed document/frame. The frame retains the token across document destruction/replacement. No-agent structural history behavior remains unchanged. This lazy invalidation avoids unsafe callbacks or deleting an action while another action is executing.

When stale agent history is cleared, an already modified active document preserves its dirty baseline (`SetExceededFlag(true)` before `ResetUndo`), so undoing a later action cannot mark retained changes as saved. `PopulateUniquePatterns` also renews identity after preparing its copy and before replacing/renumbering the track. Focused source tripwires cover these integration hooks; the real native edit → length change → edit → undo and repopulation-conflict sequences remain unexecuted.

### Bounded failure handling

`History::PrepareCapacity` reserves both existing private stacks to their 64-entry maximum before ownership transfer or mutation. Either reserve can fail without changing logical entries, order or redo. Existing Push/Pop semantics and the Action virtual interface are unchanged. The successful reply and new action are allocated before mutation.

The dedicated action defers its initial Redo until AddAction has recorded it. Thus the commit's view/title/modified notification failures cannot leave an **unrecorded** pitch mutation. Successful application is read back before returning success. A post-record/commit failure is conservatively `outcome_unknown`, with history retained; it is not an unchanged-state rejection. A rejected SaveState is deleted by AddAction, and the caller does not dereference it.

This is not an absolute out-of-memory rollback framework: catastrophic allocation failure in parsing, error construction or transport reply handling can prevent any reply. Other native actions retain their existing exception behavior. MFC notification/teardown/audio-lock execution must still be checked on the actual native build.

## Verification evidence and limits

The fixture builds the **production TCP transport, edit parser/validation/serialization/application helper, native note equality, and production History**. For Linux compilation only, a temporary copy of `Action.cpp` omits its MFC PCH include; its remaining implementation is unchanged. The fixture document and Action subclass are synthetic. Fixture-only `macro 63 OP 0` controls are not tracker operations and are never compiled into the native application.

Test-first baseline: the first new-suite run observed 14 tests, 20 assertion failures (including opt-in subtests), all new-operation failures being `unknown_command`; the pre-existing unauthorized-before-parse behavior passed. This establishes unavailable operations, **not independent RED execution of each deeper rule**. The first implementation run exposed one fixture maximum-channel assumption (29 instead of native 28); that fixture/test boundary was corrected. Subsequent coverage adds real first/second-reserve allocation fault injection, entry/redo ordering, allocation-free prepared Push/Pop, the 64-entry limit and preservation of no-agent history.

```sh
python3 -m unittest discover -s tests -p 'test_native_pitch_edit.py' -v
python3 -m unittest discover -s tests -p 'test_local_agent_bridge.py' -v
python3 -m unittest discover -s tests -p 'test_musical_inspection.py' -v
python3 -m unittest discover -s tests -p 'test_instrument_inspection.py' -v
python3 -m unittest discover -s tests -p 'test_inspection_headers.py' -v
```

Observed final delegated checks (all exit 0): pitch suite **18 tests**, transport **11**, musical inspection **6**, instrument inspection **5**, header macro smoke **1**; **41 tests total**. `git diff --check` was silent, and Python ElementTree parsed both project XML files. These are focused delegated checks, not the parent-owned integrated suite or baseline differential.

Tests use OS-temporary fixture binaries only and clean them at teardown. Public TCP responses/status demonstrate rejection preservation, full-byte conflicts, no-op/redo retention, pitch preservation, navigation/fixed-address behavior, shared/unreferenced patterns, identity/structural controls, request/reply bounds and a caller closing without consuming a write reply after a separate public oracle confirms application. This last case demonstrates an abandoned result, not an injected native network failure. Busy/unloaded/identity-failure controls and document allocation counters are synthetic; they are **not native MFC proof**. Native GUID calls, deferred native Action integration, notification exceptions, real load/reorder/remove/channel lifecycle, audio responsiveness and SelectTrack behavior remain native acceptance obligations.

### Launcher verification (T2)

`tests/test_mcp_write_launcher.py` exercises public `./PROBAR-MCP.sh` with fake Wine, the production portable TCP bridge, real SDK stdio self-checks, and OS-temporary client/shell fixtures. Reports contain only flag presence/enablement, not raw credentials. It covers absent/inherited valid/inherited invalid defaults, explicit opt-in and override, clean probe/MCP/client/shell environments, caller-relative paths and literal argv, venv interpreter, unchanged config reuse, rejected/headless input, help, and an editor remaining alive after client exit.

```sh
artifacts/mcp-venv/bin/python -m unittest discover -s tests -p 'test_mcp_write_launcher.py' -v
artifacts/mcp-venv/bin/python -m unittest discover -s tests -p 'test_mcp_launcher.py' -v
bash -n PROBAR-MCP.sh
git diff --check
```

Launcher RED evidence separately observed inherited `1` reaching the tracker on a normal launch and the CLI rejecting the not-yet-implemented explicit flag. Post-implementation fixture corrections replaced inherited output pipes with temporary files (so detached-editor liveness is observable at client exit), and used an immediate-exit Wine fixture for config reuse rather than rebinding a recently used TCP port. Neither correction changes production lifecycle or proves native write execution. This suite is permission/environment evidence, not native MFC or actual Wine acceptance.

### Probe/MCP verification (T3)

`tests/test_dnft_mcp_pitch.py` uses official SDK stdio and reuses the native fixture build helpers without importing its test class into discovery. It builds production TCP/edit core and production History (temporary PCH-stripped `Action.cpp`); document/actions remain synthetic, **not MFC execution**. SDK results prove raw-byte preservation, full-cell/identity conflicts, native disabled/applicability/busy/unloaded/allocation errors, shared/unreferenced patterns, no-op redo preservation, strict input/reply validation (including duplicate JSON keys), annotations, safe filtering, lazy private fixture config/direct environment and wrong credentials. A loopback fault proxy forwards each write to that fixture before dropping/corrupting its reply or substituting `outcome_unknown`; public `writes` counters and proxy send counts prove exactly one dispatch per call for lost, malformed, truncated, `outcome_unknown`, identity/result mismatch, timeout, duplicate-field, oversized and non-ASCII replies. No real tracker is edited.

RED chronology: the initial eight-test MCP run failed with seven SDK-wrapped assertion errors and one probe-help failure: missing context/tool discovery masked deeper behavior checks. Separate direct-write/argument tests then observed two `Unknown tool: dnft_set_pitch` failures without a context dependency. These are unavailable-tool REDs, **not per-rule REDs for deeper validation, success/no-op/conflict/disabled/unknown handling**. The native per-rule RED chronology gap above remains; new MCP tests do not repair past native proof. The first implementation run passed nine of ten tests; one discovery expectation omitted SDK's `title:null` annotation field and was corrected.

```sh
artifacts/mcp-venv/bin/python -m unittest discover -s tests -p 'test_dnft_mcp_pitch.py' -v
artifacts/mcp-venv/bin/python -m unittest discover -s tests -p 'test_dnft_mcp.py' -v
artifacts/mcp-venv/bin/python -m unittest discover -s tests -p 'test_dnft_mcp_inspection.py' -v
python3 -m unittest discover -s tests -p 'test_local_agent_bridge.py' -v
git diff --check
bash -n PROBAR-MCP.sh
```

Observed delegated GREEN: pitch MCP **11 tests** (final run 53.726 s), original MCP **10**, inspection MCP **10**, transport **11**; all exit 0. No adapter stderr was emitted in SDK sessions. `git diff --check` and `bash -n PROBAR-MCP.sh` are part of the final structural checks. This evidence does not establish MFC execution.

A worker-authored, OS-temporary differential extracted only Python adapter/probe/config/inspection files from `ebdd84b6` and compared them with this implementation through official SDK clients and production portable musical/instrument/transport hosts. Valid, absent, stale and invalid direct-environment credentials matched: **88 public tool calls** (all original eleven tools plus edit-style extras rejected on each), **44 original schemas/annotations**, canonical client stdout, empty stderr and exit 0. No history-dependent differential is committed as a test; scratch was automatically cleaned. This is worker compatibility evidence, not independent review or native UI proof.

The delegated adapter work did not run a native build, Wine/live edit, mutate a user module or publish anything. Parent-owned local commits and verification are recorded in `odd/tasks/controlled-mcp-pitch.md`.

### Parent integration and independent static reviews

The parent ran the complete working-tree suite:

```sh
artifacts/mcp-venv/bin/python -m unittest discover -s tests -p 'test_*.py' -v
git diff --check
bash -n PROBAR-MCP.sh
```

All **96 tests passed in 209.955 seconds**; test, whitespace and shell-syntax exit codes were all **0**. This working tree includes the previously authorized launcher-default changes, preserved separately and uncommitted; those changes are not silently included in the pitch-edit work-unit commits.

Independent **static-only** reviews accepted the native implementation after one correction batch (dirty-baseline preservation and identity renewal on pattern repopulation), launcher permission isolation, and MCP adapter. Reviewers executed **zero tests, builds or runtime probes**; their conclusions do not independently reproduce the parent/worker execution results. No retry of the unavailable independent runtime preparation was made.

Windows compilation subsequently passed the full matrix below. **Still required and unexecuted:** separately authorized disposable-module Wine/MFC acceptance, including actual edit/undo/redo, load/replacement, structural conflicts and dirty-baseline behavior. The portable fixture tests and source tripwires do not establish these outcomes. At this integrated-suite checkpoint, no live tracker/user-module write, push or CI run had been performed; subsequent publication/build evidence is recorded in the feature task log. The documented native/MCP per-rule RED chronology limits remain unchanged.

### Native acceptance prerequisites (not yet run)

The human subsequently authorized publishing only `feat/controlled-mcp-pitch`, Windows CI, and disposable-module Wine acceptance. The first publication preparation stopped at `gh repo view`: GitHub CLI returned **exit 4**, requesting authentication. The command never reached `git push`; no branch was published and no CI was started. The user subsequently authenticated and explicitly authorized gh-managed use of their existing CLI profile, scoped to branch publication/CI/artifacts; no credential file or token was opened/copied. The upstream remote is read-only for that account, but the already configured `agent-fork` remote is `MauroGRF/Dn-FamiTracker`, with administration permission and the expected upstream parent. Publication uses only the feature branch on that existing fork; it does not create another repository or alter `origin`. Always name this fork explicitly in CI commands. Do not paste tokens into chat or put them in the task document.

Read-only feasibility checks found Wine, wineboot, wineserver, clang, 7z and curl, but **no Xvfb, xvfb-run, xdotool or MinGW cross-compiler/resource compiler**. PIL, Xlib and pyautogui Python packages are absent; system X11/Xtst libraries exist. Clang alone does not establish a usable Windows SDK/linker. These are preparation facts, not a native execution result. Dependency installation was not authorized at that initial preflight; no package or environment change was attempted then. Subsequent limited authorization and current privilege blocker are recorded below.

**Do not use the ordinary launcher for this isolated acceptance:** it explicitly assigns the older shared `WINEPREFIX`, overriding a caller-supplied prefix. A future acceptance runner must use a fresh artifact-local prefix, config, loopback credential and temporary directories directly, plus an isolated display and a controller that targets only its own tracker PID/windows. Never fall back to the user's display, global keystrokes, the existing prefix, process-name kills or global `wineserver -k`.

The planned native fixtures are newly constructed disposable `fixture-a.ftm`/`fixture-b.ftm`, following the source file writer rather than the outdated padded-header table in the format guide. Native acceptance must observe actual edit/undo/redo, no-op/redo preservation, rejection preservation, full-cell/shared-reference effects, replacement identity and the two corrected structural paths. Source tripwires or portable synthetic controls cannot substitute for these observations. Authentication is now resolved through the scoped CLI profile. The matching CI run succeeded; native execution still needs the validated artifact and an authorized isolated environment with suitable existing tools.

### Native Windows build (passed)

Published commit `e79ddb520751a92e12b1ec71d5decb7678c16bb9` on `MauroGRF/Dn-FamiTracker:feat/controlled-mcp-pitch`. [Run 46545059117](https://github.com/MauroGRF/Dn-FamiTracker/actions/runs/46545059117) completed successfully: **9/9 jobs** — cc65 prerequisite plus x64/Win32 × Release, Debug, ASAN-Release and ASAN-Debug. The watch command returned exit **0**, and a separate metadata read confirmed every job's success and the exact commit. No PR or merge was created.

CI reported a pre-existing Node.js 20 deprecation warning: affected actions were forced onto Node.js 24 by the runner. This did not fail any job. Action/dependency versions were not changed as part of this feature.

The selected x64 Release artifact is `15437814364`, named `Dn-FamiTracker_Dn0.5.3.0-75-ge79ddb52_46545059117_x64_Release`, with GitHub-reported ZIP SHA-256 `3d0db87ff2d0da78cff7fbdb5fa3a381226d66ce31e2aae6513f9105791c9e76` and size 11,289,695 bytes. The downloaded ZIP matches that size and digest. ZIP CRC, 7z integrity and extraction-confinement checks passed. Compilation and archive provenance **do not prove** actual editing, Ctrl+Z/redo, load replacement, UI/audio locking, or the two corrected structural behaviors.

### Prepared x64 executable (not executed)

- Executable: `artifacts/controlled-mcp-pitch/e79ddb52/app/Dn-FamiTracker.exe`
- Executable SHA-256: `a5f8c8fb6e0f7c5a1a4c101d06b52f5273ba6803746b1cbac3bc0dec8cc86ac2`
- Static architecture: x86-64 PE32+ (`0x8664`, optional-header magic `0x20b`); valid MZ/PE signatures.
- Evidence: `artifacts/controlled-mcp-pitch/e79ddb52/provenance.json` and `verification.json` contain the exact run/commit, archive validation and per-file hashes. These local generated artifacts are Git-ignored.
- Archive contents: 14 regular files and one directory, 63,970,031 uncompressed bytes; no traversal, encryption, symlinks, hardlinks or reparse entries found. Original ZIP/provenance remained unchanged.
- ASCII markers `DNFT_BRIDGE_ALLOW_WRITE`, `edit_context`, `set_pitch` and `CoCreateGuid` are present. The GUID import table was **not parsed**; byte-string presence is not runtime proof.

The second isolated attempt created the candidate process but did not establish controller-recognized readiness. Its final closed event does not distinguish an early exit from controller-initiated cleanup. Successful tracker opening/MCP observation is not established, and no module was edited. The user has now installed Xvfb and MinGW, and the parent verified both. The first isolated startup attempt failed in the test controller's path guard, now corrected. A second attempt created the candidate process but did not reach recognized readiness; this readiness failure is the current blocker, not missing tools or privileges. The final closed event alone does not establish spontaneous exit. Documentation/evidence updates after the CI run are local work-unit commits, not another source push or a redundant CI run.

### Dependency setup (resolved by human installation)

The human authorized Xvfb and MinGW plus necessary dependencies, **without upgrading other packages** or touching the tracker. Package-manager discovery established pacman; apt/dpkg are unavailable. A noninteractive sudo check was refused because this agent has **no new privileges**. The protection was not changed and no alternate privileged route was attempted.

The read-only pacman plan succeeded with empty stderr and proposed only six new packages: `xorg-server-xvfb`, `mingw-w64-binutils`, `mingw-w64-crt`, `mingw-w64-headers`, `mingw-w64-winpthreads`, `mingw-w64-gcc`. Their combined download is **321,696,438 bytes** (~322 MB); every package is currently absent. No package was installed, upgraded or removed. Installed disk usage was not measured; the package manager's actual confirmation must be checked before approval.

Installation required a human-owned terminal outside the agent. The user completed it; Xvfb and MinGW are now verified available. Do not disable sandbox protections, share passwords, refresh/upgrade the whole system, fall back to the user's display/prefix, or treat successful installation as native behavioral acceptance. A changed package plan involving existing-package upgrades/removals is outside the granted scope.

A bounded independent static review accepted the proposed plan and human-owned handoff (S6 only), with zero installer/test/runtime executions. In the human's own normal terminal, the authorized command is:

```sh
sudo pacman -S --needed xorg-server-xvfb mingw-w64-gcc
```

This deliberately omits repository refresh, system upgrade and automatic confirmation. Before accepting pacman's transaction, check that it contains only the necessary new packages and acceptable disk usage. Cancel if it proposes upgrades, removals, held-package changes or anything outside this scope. For stale indexes, 404s or unsatisfied dependencies, stop and retain the error; do not blindly add `-Sy` or `-Syu`. The user reported completion, and the agent rechecked both tools and package versions successfully; no further installation action is currently required. No agent privilege escalation or sandbox change is authorized by this handoff.

### First isolated startup: failed before tracker creation

The parent attempted read-only P1 once using a private authenticated Xvfb display, fresh Wine prefix and disposable fixtures. `native-e79ddb52-startup01/startup.json` records **FAIL** after 15.535 seconds: display authentication and fresh-prefix configuration succeeded, then the controller refused its candidate/fixture guard before `CreateProcessW`. The tracker did not start, no SDK reads occurred and no editing was attempted. The failed run and fresh prefix are preserved; unretained Wine services were not enumerated or killed.

A separate fixed-file, headless read-only diagnostic completed in 1.637 seconds, exit 0, with empty stderr. Both native BCrypt/hash comparisons succeeded. Wine reported `Z:\\home` as `0x00000410` (valid directory plus reparse flag), so the guard rejected an ancestor **above** the already validated repository. This identifies a false positive in the acceptance controller, not a bad tracker artifact or failed cryptographic provider.

The bounded correction must scope path validation to descendants of the authenticated repository, retaining missing/reparse/internal-link/outside-boundary checks and both fixed hashes. The corrected native Windows guard now accepts the valid fixture. Its real POSIX-file-link negative case failed: Wine followed that link without exposing a reparse attribute. That failed observation is preserved, not reclassified as a pass. An additive host-POSIX validation step now rejects the same actual link before any Wine process, alongside the retained Windows attribute/hash layer. The parent observed valid-input acceptance and exact host refusal on the existing link, with target hash/mtime and link target/mtime unchanged; 46/46 focused tests also pass. Independent static review accepted the additive host guard. The second P1 attempt then passed the guards and created the candidate process, but readiness was not recognized and cleanup completed within 19.094 seconds; no SDK/edit operations occurred. The Windows child exit code and pre-cleanup state were not retained, so spontaneous exit versus controller-initiated closure remains unresolved. A third, instrumented attempt then failed in 17.899 seconds with the child already signaled and native pre/post exit code 3 before cleanup (`closure_method:already_exited`), proving spontaneous termination for startup03 only. No recognized main class, SDK reads or edits were observed. The exact startup cause remains unknown; the class-name hypothesis did not establish a fix. Native attempts in this diagnostic cycle are stopped; the final bounded source inspection is also complete and found no explicit project exit(3) branch. The root cause remains unknown; no further native attempt will be made in this stopped cycle without a distinct evidence-producing diagnostic strategy. This application exit code is not automatically a Win32 path error. Evidence: `native-e79ddb52-startup03/startup.json`. Native Windows-reparse rejection remains modeled rather than observed. The diagnostic's success is **not** P1 acceptance; actual pitch editing, undo/redo and structural/load acceptance remain unverified. Evidence is under `artifacts/controlled-pitch-acceptance/native-e79ddb52-startup01/` and `artifacts/controlled-pitch-acceptance/build/guard-diagnostic01-result.json`. No further human action is currently needed.
