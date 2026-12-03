# Edit a phrase with one native Undo

**Windows CI and a live two-cell batch with native Undo → Redo → final Undo passed.** Candidate `7e04ce0c`
built successfully in all nine jobs of run `46978808525`. The x64 Release bundle
is downloaded; parent and independent local artifact checks pass for its
hashes, archive contents, saved provenance and PE architecture. The shared launcher initially targeted `7e04ce0c` for this acceptance. Both installed entries now follow the newer structural-frame candidate `8388aaf6`, preserving their separate Read-only/Editing flags; see [the current frame-batch delivery](mcp-frame-batches.md). The agent did not launch the
application; the human opened Editing and confirmed the current document is a
disposable copy. An already-running older window is not upgraded by retargeting
or reconnecting.

## Live acceptance (two cells, complete)

One official SDK `dnft_set_cells` call successfully changed two canonical-empty
cells in Pulse 1, frame `00`, pattern `00`, rows `01`/`03`, to C4/E4. Complete raw
readback of all six frames (1,920 visible cells), both contexts and status matched
the expected result: only those two cells and `modified=false→true` changed.
Instrument/volume/effect bytes and frame metadata were preserved. No Save or
playback was initiated. One human native Undo restored the complete baseline:
all 1,920 visible cells, contexts, metadata and `modified=false`. One native Redo
then restored both notes and the complete expected after-state, including
`modified=true`. A final native Undo restored the complete baseline again,
including `modified=false`, leaving neither temporary note in the visible song.
The entire cycle used exactly one mutating SDK/native batch request; history
operations were human-triggered and each readback was independently queried.

Local evidence (ignored) is under
`artifacts/mcp-cell-batches/live6-29c7a35c58d3e54b92aae0a50f5a4556/`, with full
before/expected/observed data and a 12-file SHA256 manifest. The earlier one-frame
preflight stopped before dispatch when its modified flag changed; it sent zero
batch writes. That failure and its separate baseline remain recorded rather
than being overwritten. Do not infer 512-cell runtime, concurrency or failure-path
coverage from this two-cell success.

## One call, explicit before-cells

`dnft_set_cells(track, document_id, cells)` edits 1–512 unique physical cells in
request order. Each entry supplies `channel`, `pattern`, `row`, `expected_cell`
(the complete 12-byte lowercase hexadecimal cell), and the same nonempty strict
`changes` object accepted by `dnft_set_cell`.

For example, after explicitly reading both cells and checking instruments:

```python
await client.call_tool("dnft_set_cells", {
    "track": 0,
    "document_id": context0["document_id"],
    "cells": [
        {"channel": 0, "pattern": selected_pattern, "row": 0,
         "expected_cell": context0["cell"]["raw"],
         "changes": {"note": {"note": 1, "octave": 4}, "instrument": 0}},
        {"channel": 0, "pattern": selected_pattern, "row": 4,
         "expected_cell": context4["cell"]["raw"],
         "changes": {"note": {"note": 5, "octave": 4}, "instrument": 0}}
    ]
})
```

Both contexts must identify the same document, track and intended addresses.
Snapshots are not reservations or revision numbers. The tool performs no implicit
reads, no loop of native single-cell writes and no automatic retries.

The native side validates **every** identity, address, complete before-cell,
merged touched field and native instrument/effect compatibility before preparing
storage or changing logical history. Retained untouched bytes are not silently
normalized. Invalid final entries reject the whole batch. Duplicate addresses
are rejected even if their patches are identical.

Addresses are physical pattern cells: every frame referencing an edited pattern
sees its changes. Frame-reference assignments and frame insertion remain separate
operations; this tool does not construct an entire frame transaction.

## Results and history

Success returns `ok`, `protocol`, `document_id`, `track`, `changed`,
`changed_count`, and ordered `cells`. Each result entry contains its address,
`changed`, and decoded `before`/`after` cell objects with lossless `raw` bytes.
The SDK independently checks every address, before-cell, merge, flag and count.

A changed batch creates one nonmerging native History action, sharing the normal
64-entry history with manual and other agent edits. One Undo/Redo exchanges the
whole batch. Mixed batches report no-op entries but stage only changed patterns.
An all-no-op batch preserves modified state, allocations, redo and history, but
still requires native startup write permission.

A complete, recognized precommit rejection establishes that the batch was not
applied. A lost, malformed, mismatching or post-recording reply is **UNKNOWN**,
including exceptions after publication or a readback failure. Re-read state and
inspect native history; never automatically resend or issue inverse writes.
`unknown_command` requires an updated tracker, not a single-cell fallback.

## Native transport and probe

The additive native command is:

```text
set_cells TRACK DOCUMENT_ID COUNT (CHANNEL PATTERN ROW BEFORE MASK PATCH)*COUNT
```

Integers are canonical decimal; identities, before-cells, masks and patches are
fixed-width lowercase hexadecimal, as for `set_cell`. The native reply uses raw
24-character before/after strings; the SDK decodes those into cell objects.

Only this operation receives a 65,536-byte request cap and 131,072-byte reply cap,
including credential, tab and terminal LF where applicable. Ordinary operations
retain their 256/2,048-byte limits; matrix reads retain their separate 32,768-byte
reply cap. Authentication and the exact native startup write gate are unchanged.
The native two-second deadline, three-second socket timeout and four-second
probe-process timeout are not extended.

The probe takes **no positional payload arguments** for `set_cells`. Its bounded
ASCII stdin contains `TRACK DOCUMENT_ID COUNT ...`, without a trailing newline;
it obtains the credential through the existing private configuration/environment
route. The SDK uses this stdin path rather than placing a large batch in Windows
argv. Older operations do not consume batch stdin. Invalid input is rejected
before socket creation; one validated request is sent once.

## Detached storage and proof limits

`PatternBatchStorage.h` prepares full 256-row arrays by unique channel/pattern.
Preparation owns its allocations without publishing them to `CPatternData`.
Before initial publication it checks original full arrays and allocation topology,
including untouched rows. Publication and Undo/Redo exchange owned pointers
without allocating. Undo can restore absent storage, not merely an allocated
empty pattern. Native action revalidation does not build another allocating plan
inside recording/commit.

The caller holds the document lock and enforces document/track lifetime. MFC
modified/title/view callbacks can throw after recording or publication, which
requires UNKNOWN rather than a universal rollback claim.

Current observed checks include six production storage tests, eleven native
TCP/core/action/History tests, and ten SDK/probe tests, including two official
stdio-to-production-native-core fixture checks. Framing limits, 512-entry batches
and allocation-disabled recording/publication pass. The isolated integrated suite
passes **262/262** tests. A base-relative differential preserves all 17 previous
tool schemas and checks 34 native replies, 17 exact CLI exit/stdout/stderr results,
and 34 official SDK calls. Independent static inspection found no confirmed
change-caused blocker; its pre-existing memory-exhaustion advisory remains outside
this change. The first integrated run's three additive-help golden failures and
the corrected focused/full passes are retained in the task log.

Exact maximal-width 512-entry serializers use 33,459 request bytes with a
128-character credential and at most 64,641 reply bytes including LF.

Portable fixtures compile actual production helpers, parser, bridge, batch action
and History, but use a modeled Document/compatibility adapter. They do **not**
prove actual MFC UI locking, callbacks, title updates or Windows runtime behavior.
No open song, installed executable, credentials or bridge settings are changed by
these implementation checks.

## Compiled Windows candidate

- Source: `7e04ce0cf6a8b6e87312ab2f58f516f15971a9d5`.
- CI: [46978808525](https://github.com/MauroGRF/Dn-FamiTracker/actions/runs/46978808525),
  all nine jobs passed: cc65 and x64/Win32 × Release/Debug/ASAN-Release/ASAN-Debug.
- Bundle: `artifacts/mcp-cell-batches/7e04ce0c/app/`.
- Executable: `Dn-FamiTracker.exe`, 5,416,448 bytes, x64 PE32+.
- Executable SHA256:
  `a0c133d2f65a94a27a6991fcdfc2e0379aa9c16717eca5e4e8d3bb7b4e1e7fe3`.
- Saved provenance and archive checks: `verification.json`, `ci-run.json`,
  `artifact-metadata.json`, `archive-listing.txt` and
  `independent-verification.json` beside the bundle.
- Independent artifact probe: exit 0, empty stderr, no actionable finding.
  Remote artifact uniqueness was checked by the parent's download helper;
  the independent probe verified local bytes and selected saved metadata,
  without replaying remote enumeration or regenerating the 7z listing.

This establishes actual Windows/MFC compilation, not execution of live batch
writes, UI locking, notifications or native Undo/Redo. The build left the original executable, launchers, running application and song
unchanged. A separately authorized launcher retarget is described below. No
second CI, PR or merge was performed; subsequent tracking documentation stays local.

## Installed shortcuts

Both installed entries invoke `tools/open_tracker_readonly.py`. The original cell-batch acceptance used `artifacts/mcp-cell-batches/7e04ce0c/app/Dn-FamiTracker.exe`; after separate explicit authorization the helper now points to `artifacts/mcp-frame-batches/8388aaf6/candidate/app/Dn-FamiTracker.exe`. This supersedes only the launch target, not the historical acceptance/build evidence above. Fresh installed-file checks match the repository templates, so the entries need no rewrite:

- **Read-only:** no write flag; inherited bridge write settings are removed.
- **Editing enabled:** exact `--allow-write`; only the child receives native
  write permission. Private configuration and desktop/Wine settings are reused.

Retargeting changes the next launch, not the running process. Before reopening,
preserve any wanted changes in the disposable copy and close the old window
yourself; do not overwrite the original song. The agent has not opened, saved or
closed the application. Any further live edits require separate authorization;
retargeting the shortcuts itself grants none.
