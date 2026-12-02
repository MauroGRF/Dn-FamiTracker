# Edit a phrase as one native transaction

**Implementation in progress.** The current tracker candidate does not expose
`dnft_set_cells` yet. The goal is one MCP request for multiple cells, full
prevalidation, and one native Undo action—not a client loop of `set_cell` calls.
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

## Current evidence

- A public native TCP test observed RED: `set_cells` returns `unknown_command`.
- Six focused storage tests pass, exercising the production helper and actual
  `stChanNote` equality through a raw-table fixture. `CPatternData.h` compiles
  with a CString stand-in; no actual MFC document or callbacks run.
- Coverage includes each preparation allocation failure, full hidden-row
  preservation, changed topology/reentrant row rejection, allocation-disabled
  publication/Undo/Redo, legacy-edit and overlapping-batch interleaving,
  duplicates, address bounds and the 512-cell limit.

Native dispatch/action/transport, SDK and regression verification are still
pending. No open song, installed executable, credentials or bridge settings
were changed. Windows compilation and live batch acceptance need later proof.
