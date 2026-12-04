# Edit frame structure in one atomic batch

Use `dnft_frame_context(track)` followed by `dnft_edit_frames(...)` to change frame references and structure without editing notes. Both tools require an updated native tracker. Discovery exposes **20 tools**; the compatibility contract requires the previous 18 tools to retain their schemas and results. The corrected remote suite and old-command differential passed; see the observed results below. The initial failed run remains recorded for provenance. Application/MFC runtime verification remains separate from portable boundary tests.

## Quick path

1. Read `dnft_frame_context` for an explicit zero-based track.
2. Copy its `document_id` and **entire** `state.patterns` matrix into the mutation's `document_id` and `expected_order`.
3. Supply 1–256 operations. All indices address the virtual result of preceding operations.
4. Check the returned `before`, `after`, and `changed`. An effective batch creates one native Undo action; a full structural no-op preserves history/redo/modified state but still requires startup write permission.

```json
{
  "track": 0,
  "document_id": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "expected_order": [[0, 0], [1, 1]],
  "operations": [
    {"op": "insert_after", "frame": 0},
    {"op": "set_reference", "frame": 1, "channel": 0, "pattern": 4},
    {"op": "move", "from": 2, "to": 0},
    {"op": "reorder", "order": [2, 0, 1]},
    {"op": "delete", "frame": 2}
  ]
}
```

The identity above is a public example, not a credential. Obtain a fresh identity and before-order from the intended document; snapshots are not reservations.

## Exact operation shapes

| Operation | Exact keys | Meaning |
|---|---|---|
| Reference | `op: "set_reference", frame, channel, pattern` | Assign one active-channel reference; pattern 0–255. |
| Insert | `op: "insert_after", frame` | Insert after an existing anchor. Choose the lowest unreferenced pattern empty over the current pattern length, independently per active channel. |
| Delete | `op: "delete", frame` | Remove one frame and its bookmarks; leave note storage untouched. |
| Move | `op: "move", from, to` | Both indices must exist before moving; `to` is the **final** index after removal. Same-index is a no-op. |
| Reorder | `op: "reorder", order` | Complete bijection of current frame indices in new order. |

Every intermediate frame count must remain 1–256. The before matrix has 1–256 rows, each with the same 1–28 active-channel count. All numeric input is exact integer input: booleans, floats, strings, nulls, missing keys and extra keys are rejected locally without sending. The document identity is exactly 32 lowercase hex characters. No range deletion, cloning, multi-track mutation or implicit read is performed.

Insertion reserves its selected slots in the virtual order; deletion can free a slot for a later insertion. If any channel has no eligible slot, the entire batch rejects. There is no fallback to pattern00, note copying, clearing or note allocation. Hidden note rows beyond current pattern length remain untouched.

## Audit the complete state

Context returns `ok, protocol, document_id, track, track_count, channel_count, physical_channel_count, pattern_length, write_enabled, state`. Mutation returns the same address/dimension metadata, replacing `state, write_enabled` with `before, after, changed`.

Each public state contains:

| Field | Representation |
|---|---|
| `frame_count` | Current active count. |
| `order` | Lowercase row-major active-reference byte hex. |
| `patterns` | SDK-decoded active-reference matrix (not present on native wire). |
| `physical_order` | All 256×28 physical-reference bytes, including inactive columns and unused tail rows. |
| `empty_patterns` | One 64-character lowercase hex bitmap per active channel. Bit `p` is LSB-first within its byte and indicates current-length emptiness. |
| `bookmarks` | Collection-order objects with exact fields `frame,row,highlight,persist,name_hex`. |

Bookmarks preserve duplicates, collection order and arbitrary name bytes, including empty/non-UTF8 names. `name_hex` is lossless hex, not decoded text. `frame`/`row` are uint32, including positions outside current frame count/pattern length; `highlight` contains three int32s and `persist` is boolean. Insert/delete shift later bookmark positions, rejecting overflow before publication. Move/reorder remap only active old frame indices. Undo restores removed bookmarks and their original fields/order.

GUI bookmark edits are not native history actions. If bookmarks on the target track have changed since a batch's current Undo/Redo boundary, that batch becomes unavailable rather than replacing those later edits. No history entries are removed: newer unaffected actions can still be undone/redone, other-track bookmark edits do not block the batch, and restoring the exact expected bookmarks makes it available again. This guard does not turn bookmark editing into an undoable operation.

The SDK independently transforms the physical table, bookmark collection and occupancy evidence from `before`; it demands exact agreement with `after` and derives `changed` from the full state. A hidden-column/tail/bookmark change is not an active-order no-op. Occupancy bitmaps must remain unchanged.

## Failure handling: never automatically retry

Only exact well-formed native **precommit** errors may report “no changes made”: `unauthorized`, `malformed`, `too_large`, `unknown_command`, `busy`, `not_loaded`, `write_disabled`, `identity_failed`, `out_of_range`, `conflict`, `allocation_failed`, `frame_limit`, `no_free_pattern`.

- Last-frame deletion uses `frame_limit`; bookmark arithmetic overflow uses `out_of_range`.
- Invalid operation/permutation syntax uses `malformed`; stale full before-order uses `conflict`.
- `unknown_command` requires an updated binary. There is no scalar fallback.
- `snapshot_failed`, `outcome_unknown`, unrecognized errors, malformed replies, mismatched state, lost connections and timeouts are **unknown outcomes**, never evidence that no changes occurred.
- Every native post-record error must be `outcome_unknown`. Re-read context and inspect native history before deciding what to do; neither SDK nor probe resends.

## Probe wire and budgets

`frame_context TRACK` uses positional arguments and never consumes stdin. Only the new `edit_frames` path consumes its own bounded ASCII stdin payload containing the complete positional tail, without a newline:

```text
TRACK DOCUMENT_ID BEFORE_FRAME_COUNT CHANNEL_COUNT BEFORE_ORDER_HEX OP_COUNT OPS...
```

Operations encode as `S FRAME CHANNEL PATTERN`, `I FRAME`, `D FRAME`, `M FROM TO`, `R COUNT INDEX...`. Decimal scalars and single spaces are canonical; hex is lowercase; no trailing tokens. The probe adds the credential/TAB/command/LF framing. Credentials never enter argv or diagnostics.

| Boundary | Request cap | Reply cap |
|---|---:|---:|
| `edit_frames` | 524288 | 262144 |
| `frame_context` | 256 | 262144 |
| Existing legacy commands | 256 | 2048 |
| Existing `frame_matrix` | 256 | 32768 |
| Existing `set_cells` | 65536 | 131072 |

Caps include wire framing (reply LF included). Native/socket/process deadlines remain 2/3/4 seconds. No existing command gains stdin consumption or larger budgets. All test configuration and TCP replies are fixtures; these tests do not establish actual Windows/MFC execution or live-document behavior.

## Portable verification and Windows build

The existing on-push `.github/workflows/build-artifact.yml` retains its Windows 2022 cc65 job and eight x64/Win32 Release/Debug/ASAN matrix builds. A separate Ubuntu job, with read-only repository permission and a 30-minute job limit, prepares Python 3.14 and the unchanged official SDK pin (`mcp==2.3.0`). It requires `g++` on PATH. The portable job has no dependency on Windows builds; within that job verification is strictly sequential, not concurrent.

The job runs these commands once, using its own SDK interpreter:

```sh
python -m venv artifacts/mcp-venv
artifacts/mcp-venv/bin/python -m pip install -r tools/requirements-mcp.txt
artifacts/mcp-venv/bin/python -u -m unittest discover -s tests -v
artifacts/mcp-venv/bin/python -u tools/verification/frame_batch_compat.py \
  --evidence-json artifacts/mcp-frame-batches/verification/compatibility.json
```

These are **GitHub execution instructions**, not authorization to run compilation or tests locally for this task. There is no new workflow trigger, dispatch, retry, or automatic rerun. The differential is an independent step after the suite has ended: it also runs after a failed suite unless the job is cancelled or the suite was skipped. Each step retains its own exit code; a failed suite still fails the job even if the differential succeeds. Separate complete stdout/stderr logs (including unittest totals), exit-code files, and differential JSON are uploaded with `always()` as `mcp-frame-batches-verification_<run_id>`. Output is unbuffered and streamed to the Actions log; no `tee` pipeline replaces the verifier's exit status. Cancellation or the overall job timeout can prevent final evidence from being written/uploaded.

### Reproducible old-command differential

`tools/verification/frame_batch_compat.py` is a standalone verification tool, **not** a unit test that reads Git history. Invoke it from the repository root with the official SDK virtualenv interpreter. `--help` describes the optional `--evidence-json PATH` output. Git must have the complete base commit `394294934bec666d15c885ca6f05e18163ac261a`; the workflow uses `fetch-depth: 0`. The tool archives only that commit's `Source`, `tools`, and `tests` into owned system-temporary scratch and compares them with the current tree. No absolute home directory or existing artifact virtualenv is embedded.

The guarded totals on **each** side are 36 native TCP replies, 18 CLI exit/stdout/stderr captures, 36 SDK calls, and 18 legacy tool schemas. The TCP and SDK cases include the changed input (`edit_frames` as an extra token/key) on every legacy command. Only the two additive tools are excluded from legacy schema comparison, and only the complete advertised argparse command-choice list may lose the additive `frame_context,edit_frames` suffix for comparison. Existing random document identities are canonicalized in responses as in the prepared differential; other payloads, errors, schemas, and CLI exit/stdout/stderr are compared without relaxation.

Only fresh `g++` invocations in the differential receive a 90-second compilation budget. Noncompiler helper bounds remain unchanged (20 seconds for archive subprocesses, 5 seconds for CLI captures/readiness, 8 seconds for SDK client reads, 3 seconds for host teardown/socket operations). These fixture supervision bounds do **not** replace the native/socket/probe protocol deadlines of 2/3/4 seconds. No failed command or timeout is retried. Compiler and adapter diagnostics are preserved; JSON reports PASS totals or FAIL diagnostics and a failure exits nonzero. Temporary archive, source adapters, executables, and stderr files are owned and removed by the tool's temporary contexts. Fake bridge credentials and fresh loopback ports are used; inherited `DNFT_BRIDGE_*` settings are replaced, no private config is supplied, and no tracker application is launched.

### What the checks can establish

- The full discovery command includes the existing command-preservation tests, `test_dnft_mcp_frame_batch.py`, `test_native_frame_batch.py`, and any prepared native/SDK integration tests. Actual test counts and outcomes come only from the uploaded run logs.
- Portable native fixtures exercise production parsing/core/storage/history boundaries without the Windows application. SDK tests exercise public stdio/probe/TCP boundaries with controlled fixture replies. Modeled cursor/selection checks are not actual MFC UI coverage.
- The original Windows jobs build candidate binaries with MSVC/MFC. A successful build alone does not establish Undo/Redo, UI selection safety, real bridge startup permissions, or behavior in a live document.
- No real configuration, credentials, song mutation, application launch, playback, Save, or agentic UI/settings work is part of these checks. Real-runtime validation remains separately authorized work.

### Initial failed attempt: candidate `6e354187`

[Workflow 47032483495](https://github.com/MauroGRF/Dn-FamiTracker/actions/runs/47032483495) ran once against `6e3541879b3cb326859da1758e92608ca1b832f5`:

| Check | Observed result |
|---|---|
| Windows build/package jobs | 9/9 passed (cc65 plus eight matrix builds). |
| Complete portable suite | **Failed:** 308 tests in 402.553 seconds; 305 passed, two failed, one errored, zero skipped; exit 1. |
| Native frame cases | 25/26 passed, including official SDK/native history and both bookmark guards; framing test errored before its fragmentation assertions. |
| Old-command differential | Passed: 36 TCP replies, 18 exact CLI captures, 36 SDK calls, 18 unchanged schemas; empty adapter stderr and host exit 0. |

Failures exposed a synthetic `min` macro/header incompatibility, an EOF-based test reader reporting TCP reset, and a launcher test depending on an absent historical binary. Scoped source/fixture corrections were prepared after these failures and subsequently verified by the corrected portable run below. The frame reader still fails on reset before a complete LF; the first failure did not record whether LF had already arrived. Production launcher defaults, authentication, transport caps and deadlines remain unchanged.

The downloaded x64 Release executable is at local `artifacts/mcp-frame-batches/6e354187/candidate/app/Dn-FamiTracker.exe` (5,444,096 bytes; SHA256 `38cac279045cffebee764b7542321fc49f173b039487bb004701a53df31a679a`). GitHub digest/run/head, ZIP/7z structure and AMD64 PE32+ were checked. Its manifest explicitly records `ci_conclusion: failure` and `candidate_approved: false`. **It does not contain the follow-up corrections and is not approved for use.** It was not opened or selected by the launchers. Full logs and the differential report are retained locally under `artifacts/mcp-frame-batches/6e354187/portable-evidence/`.

The initial authorized publication/workflow budget was consumed. The human authorized one additional corrected publication/workflow after independent review found no concrete blocker. That corrected run succeeded as recorded below; no automatic rerun beyond that authorization is permitted. Windows application/runtime acceptance remains outstanding.

### Corrected candidate: `8388aaf6`

[Workflow 47131740563](https://github.com/MauroGRF/Dn-FamiTracker/actions/runs/47131740563) completed successfully against `8388aaf600db0b5c84997019c58a6910d1c8b1f0`:

| Check | Observed result |
|---|---|
| Complete workflow | **10/10 jobs passed:** nine Windows build/package jobs and portable verification. |
| Complete portable suite | **314/314 passed** in 405.624 seconds, zero skipped; exit 0. |
| Native frame cases | **26/26 passed**, including official SDK/native mixed-batch history, bookmark guards, framing/auth/caps and modeled selection. |
| Dedicated LF reader | **5/5 passed**, including exact-cap acceptance, over-cap rejection and reset/EOF boundaries. |
| Old-command differential | **Passed:** 36 TCP replies, 18 exact CLI captures, 36 SDK calls, 18 unchanged schemas; empty adapter stderr, host exit 0. |

All three failures from the initial run are included in this successful complete suite. No protocol caps/deadlines, production launcher default or authentication rules were relaxed. The original failed evidence and candidate remain unchanged.

Artifact `15736090760`, `Dn-FamiTracker_Dn0.5.3.0-160-g8388aaf6_47131740563_x64_Release`, was downloaded once. The local executable is `artifacts/mcp-frame-batches/8388aaf6/candidate/app/Dn-FamiTracker.exe`: **5,444,096 bytes**, AMD64 PE32+, SHA256 `07667713be3abeb22dc3d83bdb7641ea1d6e92b70a4b1e04220caaf57fbb1b8b`. ZIP SHA256 is `c9de9d0cb78aef9542f4ce120f81b670a1778d69f18d8677cbc8eebb92bcd137`; 7z SHA256 is `8eccdae204b3d88894f3bea9a7129be796f9bafa272d749cdc9bcbdabc8da3db`. Parent and independent checks bind the run/head/artifact/digest and validate archive paths/CRC, 14 extracted files (65,088,235 total uncompressed bytes) and the PE image. Independent `7z t` and all 14 streamed-member comparisons passed. Portable evidence ZIP members also match their retained files. At artifact-validation completion, the candidate manifest was approved **only for Windows-build, portable-behavior and delivery-integrity scope**, with application/runtime validation explicitly false. The later, separately authorized limited live acceptance is recorded below; it does not establish comprehensive GUI/runtime coverage.

The independent reviewer initially encountered a listing-parser error (`Folder` versus directory `Attributes = D`); after diagnosing that representation, its corrected remaining validation and all archive checks exited 0. This was a verifier-script issue, not a candidate or CI failure. No tests or compilers were rerun locally.

Full suite stdout/stderr/exit codes and differential JSON are retained under local `artifacts/mcp-frame-batches/8388aaf6/portable-evidence/files/`; candidate provenance is in the sibling `candidate/verification.json`. This validation covers the Windows build and portable behavior, **not actual MFC UI/navigation, live bridge startup or live Undo/Redo**. At artifact-validation completion, the executable was not launched, existing shortcuts had not been retargeted, and no song/private configuration was changed. The separately authorized shortcut update below changes the next-launch target only. Agentic UI and in-application MCP settings remain deferred.

## Current desktop shortcuts

After explicit authorization to update the existing pair, both entries in `/home/mauro/Escritorio/Instaladores/` use the shared helper's `8388aaf6` target:

- `dnft-mcp-readonly.desktop` — **Read-only**, no write flag; inherited bridge credentials/write settings are stripped before loading the existing private configuration.
- `dnft-mcp-edit.desktop` — **Editing enabled**, exact `--allow-write`; write permission is supplied only to the native child.

The installed entries already match their generic repository templates; changing `tools/open_tracker_readonly.py` updates both without rewriting their bytes, ownership or executable mode. Verified backups are in local `artifacts/mcp-frame-batches/8388aaf6/desktop-backup/`. The helper retains `load_config(create=False)` and the existing desktop/Wine environment; it does not create or alter private configuration. Its help names the new candidate. Six lightweight checks intercept configuration loading and `os.execvpe`, never invoking Wine/the tracker; the new-target expectations were observed RED then GREEN. Independent final shortcut verification passed: installed-file type/owner/mode/hash and backup equality, exact template/argv/path binding, candidate identity and the two-literal helper diff were checked without running the application. Read-only and Editing permissions remain distinct.

Retargeting does not upgrade a running window. Preserve wanted work and close any old window normally before opening the desired shortcut yourself. No application was opened, closed, saved or controlled by the shortcut update. The human subsequently opened Editing and authorized the separate live acceptance below.

## Limited live acceptance: one batch and native history

The human opened the Editing shortcut and authorized testing the current document (`11ad4196e9e00442aafc6f569c202378`). Parent checks passed for **one six-operation batch → one native Undo → one Redo → final Undo**. Independent final evidence review passed: **19/19 artifact hashes/lengths and 21/21 named model, equality and provenance checks**, using four offline read-only commands (all exit 0), without re-exercising the application. The record is `odd/tasks/mcp-frame-live.md` (three tasks); local full snapshots and retained failures are under `artifacts/mcp-frame-batches/8388aaf6/live-11ad4196e9e00442aafc6f569c202378/`.

Baseline: seven tracks; selected track 0 has six channels, one frame and 256 rows. Capture included seven complete structural contexts and all **1,536 raw cells** of its original frame. Empty-pattern bitmaps showed pattern 0 nonempty and patterns 1–255 empty in each channel. Bookmarks were empty. Every initial physical reference byte was zero.

A single `dnft_edit_frames` request executed:

1. Insert after frame 0, creating temporary B with pattern 1 in every channel.
2. Insert after frame 1, creating temporary C with pattern 2 in every channel.
3. Set B's channel 0 reference to pattern 0.
4. Move C to index 0: C, A, B.
5. Reorder `[2,0,1]`: B, C, A.
6. Delete index 1 (temporary C): B, A; original A is retained.

Expected final matrix: `[[0,1,1,1,1,1],[0,0,0,0,0,0]]`. The full physical table matched a model saved **before dispatch**: only byte offsets 1–5 became 1; all other 7,163 bytes stayed zero. The reply's complete before/after states, empty bitmaps and empty bookmarks matched. The other six structural contexts were unchanged. The original frame's raw cells were identical after the batch.

| Phase | Observed state |
|---|---|
| Batch | Two frames, modified=true; full expected physical state; original 1,536 cells unchanged. |
| Single human Undo | One frame, modified=false; seven complete contexts, status and original 1,536 cells exactly equal baseline. |
| Single human Redo | Two frames, modified=true; seven contexts, status and all 3,072 cells of both frames exactly equal the captured post-batch state. |
| Final human Undo | One frame, modified=false; seven complete contexts, status and original 1,536 cells exactly equal baseline. Twelve strictly sequential reads, zero errors. |

Only **one MCP mutation** was sent. The human performed native history commands; the agent sent no keyboard events, Save, playback, note/instrument changes, private-configuration access or compensating mutation. Final original-cell SHA256: `323ad4b1df1eec030e0221424ea285d3caabed5bda8100a8306783069d39b075`.

**Read failures remain part of the evidence:** two of 16 concurrent post-batch reads returned bridge-unavailable/invalid-reply errors; two fresh sequential diagnostic inspections succeeded. Later, despite sequential scheduling, one Redo page read returned document-busy. After explicit human retry authorization, that page and the remaining unattempted page succeeded. Neither failure proves a concurrency root cause. All subsequent tracker requests are strictly sequential; there were no mutation resends, timeout changes or retry loops. Multi-page reads are not globally atomic snapshots.

**Coverage limits:** process-image identity was not independently inspected (candidate association follows the human's reported shortcut opening). No nonempty bookmark shifting/history veto, maximum-size batch, no-op/redo preservation, conflict rejection, inactive-selection UI behavior or readonly-startup negative test was exercised live. Raw notes in initially unreferenced patterns were not captured before mutation; their bitmaps stayed unchanged. This is bounded real-document history evidence, not comprehensive GUI acceptance. Agentic UI and in-app MCP settings remain deferred.

## Review path

Review the independent validator/model in `tools/dnft_mcp_frame_batch.py`, then additive SDK registration and probe routing, then fake-native public tests in `tests/test_dnft_mcp_frame_batch.py`. Parent-owned integration crosses the production native boundary and checks old-command compatibility separately.
