# Insert a frame without copying notes

This stage adds guarded, explicit-address insertion after an existing frame.
Windows candidate35eac703 compiled successfully in CI46914759831 (all9 jobs).
Live acceptance is still pending; the previously opened matrix executable does
not implement this operation. Do not exercise it on the user's original song;
live checks require disposable state. No app or shortcut was replaced.
The guarded reference change and native undo/redo/final undo passed on the test
copy, restoring 1,920 visible-cell views and metadata. One append then produced
frame06 with 320 canonical-empty cells while preserving the previous six frames;
its native undo/redo remains pending. Initial `busy` and an incorrect diagnostic
expectation that copied the old frame's effect legend remain recorded failures;
a separate audit asserts the empty frame's legend is exactly empty. Neither
mutation was resent. These checks are not full-module byte or hidden-data proof.

## Empty-pattern policy

Before insertion, each active channel must have a pattern slot that is both:

- Unreferenced by any active frame in the same track/channel.
- Empty according to the native check over the current pattern length.

The lowest qualifying slot is selected independently per channel. If any channel
has none, reject the **entire** insertion with `no_free_pattern`, without changing
references, notes, allocation cardinality, bookmarks, modified or logical history.
Read-only occupancy scans are expected; they do not allocate pattern storage.

This deliberately differs from the editor's `InsertFrame` fallback: there is
**no fallback to pattern00**. Slot00 may still be selected if it genuinely meets
the two conditions. An unused slot with visible orphaned notes is not eligible.
Hidden rows beyond the current pattern length remain untouched, not guaranteed
empty. Nothing clones, clears, normalizes, erases or allocates note storage.

## MCP tool

`dnft_insert_frame` takes five required arguments, without coercion or extra keys:

```json
{"track":0,"frame":0,"document_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","expected_frame_count":6,"expected_patterns":[0,0,0,0,0]}
```

This dummy identity is not a request for the user's open song. `frame` is the
existing anchor, not the new row index. The vector is a strict integer array;
wire encoding is handled internally. The new tool advertises write/destructive/
non-idempotent hints. Discovery becomes17; the previous16 schemas/results remain
unchanged. The compiled candidate is available at
`artifacts/mcp-frame-insertion/35eac703/app/Dn-FamiTracker.exe`; the human opened
the editing shortcut on a declared disposable copy. The shared launcher targets
this candidate, preserving
read-only/editing separation. Both installed entries in
`/home/mauro/Escritorio/Instaladores/` were validated against the repository
templates and invoke that helper; only the editing entry passes `--allow-write`.

The SDK/probe require the exact success fields below, including matching identity,
anchor/inserted index/counts, changed:true and a bounded complete vector. Each
selected pattern must differ from its own anchor reference (fresh slots cannot
already be referenced there). This does not independently prove emptiness or
module-wide nonuse; native preparation establishes those. A separate matrix read
verifies the resulting reference vector. Lost/invalid postapply replies remain
`Frame insertion outcome unknown. Re-read the frame order and inspect native
history; do not retry automatically.` No automatic resend, read or fallback.

## Native command

```text
insert_frame TRACK AFTER_FRAME DOCUMENT_ID EXPECTED_FRAME_COUNT EXPECTED_PATTERNS
```

All five fields are required. Track0–63, anchor frame0–255 and expected count1–256
are canonical unsigned decimal: no signs, coercion, leading zeros except `0`,
extra whitespace or fields. Document ID is 32 lowercase hexadecimal characters.
Expected patterns are 1–28 concatenated two-digit lowercase hex values, in the
same ascending packed active-channel order as matrix metadata. This is not a
physical-channel-ID mask or a vector for only a selected subset of channels.

Use a separate matrix read of the anchor with **all channels**, e.g. one row,
to obtain document ID, current frame count and the entire anchor reference vector.
The anchor must exist. Insertion occurs at `anchor+1`; after the last existing
frame means append. There is no before-first, pseudo-row anchor, batch, clone,
delete or subtune operation in this unit.

Under the existing UI/document lock, preparation checks startup write capability,
actual identity/dimensions, address, document/count/full-anchor equality, capacity
and finally empty/free slots. Count256 rejects with `frame_limit`. No permission,
guard, capacity or empty-slot failure may leave a partially inserted frame.
Document identity is not an order revision/reservation: count+anchor checks do
not detect arbitrary unrelated edits or ABA. Channel reconfiguration retains its
existing identity/lifetime invalidation; insertion does not renew identity.

Authentication, deadlines and limits remain unchanged. The longest bounded
request is **243 bytes**, including a128-byte token, tab and newline, below the
existing256 cap. Replies remain2048; only frame_matrix has the32768 budget.

## Reply, history and bookmarks

Example with a dummy identity, five channels and selected slot01 in each:

```json
{"ok":true,"protocol":1,"document_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","track":0,"after_frame":0,"frame":1,"changed":true,"frame_count_before":6,"frame_count_after":7,"patterns":[1,1,1,1,1]}
```

The field set is exact. `after_frame` echoes the anchor, `frame` is anchor+1,
before count matches the request and after count is one greater. The selected
vector is the actual prepared active-channel vector; insertion always changes
structure, so there is no no-op success. Scalar count/reference readback follows
commit; matrix verification is a separate explicit request, not an implicit call.

Reply, history capacity and Action storage are prepared before mutation. The
actual insertion Action records ownership with initial Redo disarmed, then calls
native AddFrames and installs the saved active-channel vector. It never uses the
UI-captured/free-slot-recomputed CFActionAddFrame or any clone/clear action.

All available reference columns shift using native AddFrames; inserted inactive
columns retain native00 initialization, not an empty-note guarantee. Preexisting
bookmarks shift with their frames. Undo removes only the inserted row using native
RemoveFrame, whose bookmark shift precedes shrinking count, preserving valid
preexisting bookmarks including the old last frame. This does not promise to
restore already-invalid out-of-range bookmarks or retain bookmarks subsequently
created on the inserted frame. Redo reuses the saved slots without rescanning.

Selection/cursor/clipboard state is not captured, actions do not merge and shared
lifetime invalidation runs before history pop/bookkeeping. A recorded action that
never inserted a row must not remove an existing row on Undo. Existing native
modified/exceeded-flag bookkeeping is retained, not replaced by a custom policy.

Precommit errors have the exact `{"ok":false,"error":"CODE"}` envelope. In
addition to existing permission/auth/grammar/identity/range/conflict/loading/
allocation/snapshot errors, this operation defines `frame_limit` and
`no_free_pattern`. Exceptions or failed readback after recording/commit, a lost
reply, invalid/unexpected replies and `outcome_unknown` do not prove rejection.
Treat them as **UNKNOWN**, re-read the order and inspect history; never retry
automatically. Do not infer unchanged data just because the transport failed.

## Verification boundaries

`tests/test_native_frame_insertion.py` drives public production TCP/core parsing,
preparation and the actual templated insertion Action plus native History. The
synthetic document has mutable frame counts, reference tables, note backing,
bookmarks and read/write/allocation/lifetime counters. It models document methods
including free-slot lookup and bookmark insertion/removal; it does not compile
or establish execution proof of native CFamiTrackerDoc, MFC AddAction, actual UI
locking/notifications, selection behavior or modified/exceeded bookkeeping.

`tests/test_dnft_mcp_insertion.py` uses the official MCP SDK and that isolated
fixture. It verifies strict pre-coercion arguments/zero-send local rejection,
exact discovery/results/errors, explicit matrix verification and one-send UNKNOWN
classification for both lost and invalid replies after an actual fixture
insertion. Those assertions do not execute the user's open application.

The fixture checks no-free atomic rejection, genuinely free00, orphan notes,
hidden rows, full-token/full-channel wire size, capacity, guards, preserved
backing data, shifted/restored bookmarks, selection-independent undo, deterministic
redo/no merge, preallocation/revalidation failures, post-record ambiguity and stale
lifetime. Native source inspection separately establishes const occupancy lookup,
scalar/nonallocating reference edits and safe bookmark/count ordering. Windows/
MFC compilation now passed all8 platform/configuration builds plus cc65 in the
single authorized CI run. Actual application insertion/undo, UI locking/notifications,
allocation and playback behavior remain pending controlled live acceptance.
Portable acceptance passed: **235/235 integrated tests**, including11 native
insertion and10 official-SDK cases. The16-tool differential compared32 native
replies,16 exact probe exit/stdout/stderr cases,32 SDK calls and16 unchanged
schemas; independent static review passed without running native Windows code.
These are isolated implementation checks, not permission to edit the open song.

Execution results, review evidence and the deferred acceptance boundary are kept
in the [feature log](../odd/tasks/mcp-frame-insertion.md).
