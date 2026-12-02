# Edit a phrase as one native transaction

**Native implementation passes portable checks.** The installed Windows candidate
still does not expose `dnft_set_cells`. Native grouped transactions and application
dispatch are wired in source; the SDK/probe boundary is the next commit slice.
The operation uses full prevalidation and one Undo, not a loop of cell writes.
Existing single-cell and frame-reference tools keep their contracts.

## Scope

The planned API takes one track, document identity and an ordered array of
1–512 cells. Each cell has explicit channel/pattern/row, the complete expected
12-byte cell, and the same partial changes accepted by `dnft_set_cell`.
Frame-reference assignments are separate operations.

All entries must pass identity, address, before-cell, merged-note and native
instrument/effect validation before storage or logical history changes.
Duplicate addresses are rejected. An all-no-op batch must preserve modified
state, redo and history. Mixed batches report every entry, changing only those
whose merged cell differs.

## Detached storage

`PatternBatchStorage.h` prepares full 256-row arrays by unique channel/pattern.
Preparation owns its allocations without publishing them to `CPatternData`.
This preserves hidden rows and previously absent pattern storage on failure.
Before initial publication, the prepared transaction checks the original full
arrays and allocation topology, including untouched rows.

Publication and subsequent Undo/Redo exchange owned pointers without allocating.
Undo can restore a genuinely absent pattern, not merely an allocated empty one.
The caller must hold the document lock and enforce document/track lifetime.
MFC modified/title/view callbacks and history ownership are outside this helper.
An exception after recording/publication or a lost/invalid reply remains an
**unknown outcome**; no automatic resend or compensating write is permitted.

## Bounded batch probe

The new probe command `set_cells` takes no positional payload arguments. Its
bounded ASCII stdin contains `TRACK DOCUMENT_ID COUNT` followed by ordered
`CHANNEL PATTERN ROW BEFORE MASK PATCH` records, without a trailing newline.
Use canonical decimal and fixed lowercase hex, with 1–512 unique addresses.
The credential stays in the existing environment/private configuration route:

```sh
printf '%s' "$BATCH_BODY" | python tools/agent_bridge_probe.py set_cells
```

This path sends once, validates the whole result and never falls back to repeated
single-cell writes. Only batch requests/replies receive caps of 65,536/131,072
bytes including framing; old operation caps and deadlines remain unchanged.
Malformed, lost or mismatching results are UNKNOWN, never an automatic retry.
The MCP tool registration is the next commit slice; current Windows builds still
need an explicitly authorized upgrade before this operation can be used live.

## Current evidence

- Initial public TCP RED was `unknown_command`; the current eleven public native
  tests pass, exercising production parser/core/action/storage/History with a
  modeled Document, not actual MFC UI locking or compatibility callbacks.
- Six focused storage tests pass, exercising the production helper and actual
  `stChanNote` equality through a raw-table fixture. `CPatternData.h` compiles
  with a CString stand-in; no actual MFC document or callbacks run.
- Coverage includes each preparation allocation failure, full hidden-row
  preservation, changed topology/reentrant row rejection, allocation-disabled
  publication/Undo/Redo, legacy-edit and overlapping-batch interleaving,
  duplicates, address bounds and the 512-cell limit.

Native tests cover last-entry rejection, duplicates, permission even for no-op,
allocation failures, all-no-op redo preservation, history capacity/interleaving,
post-recording UNKNOWN, framing and dedicated request/reply caps. Recording,
publication and readback pass with all fixture allocations disabled. Maximal-width
512-entry messages use 33,459 request bytes and at most 64,641 reply bytes.
MCP registration and complete regression verification follow in separate slices. No open song, installed executable, credentials or bridge settings
were changed. Windows compilation and live batch acceptance need later proof.
