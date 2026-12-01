# Inspect one bounded frame page

`frame_matrix` captures a read-only, row-aligned page across selected channels in
one native document/UI lock. A 64-row, five-channel frame fits in **one capture**.
The native application build and live acceptance are **deferred** until the later
frame-management integration; portable tests do not mean today's executable has
this command. An old executable returns `unknown_command`: request an updated
tracker, never silently fall back to per-channel reads.

## Request

```text
TOKEN<TAB>frame_matrix TRACK FRAME ROW_START ROW_END CHANNEL_MASK<LF>
```

All five arguments are required on the native wire. Decimal arguments are
unsigned canonical decimal (no signs, whitespace, leading zeroes, or values over
65535). Track, frame and rows are zero-based. Rows are inclusive.

| Desired range | ROW_START | ROW_END |
|---|---:|---:|
| Entire frame | 0 | 256 |
| Beginning through row 15 | 0 | 15 |
| Row 16 through the end | 16 | 256 |
| Rows 16 through 31 | 16 | 31 |

`256` is only an end sentinel, resolved to the current last row. Explicit ends
must be within the current pattern length; reversed ranges and out-of-range
addresses fail, without clamping.

`CHANNEL_MASK` is exactly seven lowercase hexadecimal digits. Bit *n* selects
native channel index *n*. `0000000` means all current channels; `000001f` selects
indices 0–4. A nonzero mask referencing nonexistent channels fails. Channels are
always returned in ascending order. The dependent MCP boundary may expose
omitted channels as all; omission is not native syntax.

The existing 256-byte request cap includes token, tab and newline. Authentication,
128-character maximum token, two-second deadline, single-client polling, partial
send behavior and strict LF framing are unchanged. CRLF is not accepted.

## Successful reply

One JSON object plus LF, at most **32768 wire bytes**. Only a successfully parsed
`frame_matrix` request gets that budget. Every legacy read/write/status reply
keeps its 2048-byte wire budget. Empty, oversized or literal-CR/LF callback
outputs become `snapshot_failed`.

| Field | Meaning |
|---|---|
| `ok`, `protocol` | `true`, `1` |
| `document_id` | 32 lowercase hex characters from `AgentLifetime`; document identity, **not a revision** |
| `track`, `frame` | Requested address |
| `track_count`, `frame_count`, `channel_count`, `pattern_length` | Validated native document dimensions |
| `requested_start`, `requested_end` | Inclusive requested range; end sentinel already resolved |
| `row_start`, `row_end` | Inclusive returned rows |
| `next_row` | First unreturned row, or `null` when the requested range is complete |
| `channels` | Ascending selected metadata objects: `channel`, native `id`, native `chip`, per-channel `pattern`, `effect_columns` (1–4) |
| `encoding` | Exactly `"cell12hex-row-major"` |
| `data` | Concatenated 24-lowercase-hex-character cells, row first, then ascending selected channel |
| `effect_legend` | Used, unambiguous native effect letters grouped by chip; see below |

Each cell contains exactly these twelve stored bytes:

```text
note octave instrument volume effect0 param0 effect1 param1 effect2 param2 effect3 param3
```

All four effect slots are retained, even those hidden by `effect_columns`.
No note, octave, instrument, volume, effect ID or parameter is normalized.
Unknown IDs, special-note octaves, noise values, echo bytes and `EF_NONE` with a
nonzero parameter remain exact. Reads use nonallocating `ReadPatternNote` and
`LocalAgentEdit::Encode`, not mutable pattern getters. JSON/string allocation is
expected; it is not pattern-storage allocation.

### Authoritative effect legend for renderers

The exact additional schema is:

```json
{"effect_legend":[{"chip":4,"effects":[{"id":26,"letter":"H"}]}]}
```

Groups are ordered by chip value (0, 1, 2, 4, 8, 16, 32); effect entries are ordered
by numeric ID. Only IDs used in the returned cells on that chip are considered.
A letter is included **only** if native `EFF_CHAR[id]` is defined and native
`GetEffectFromChar(letter, chip, &valid)` reports valid and resolves to that exact
stored ID. Aliases therefore cannot silently change meaning: for example `H`
can name sweep-up on 2A03, modulation depth on FDS, envelope type on S5B, or a
VRC7 register port. Empty groups are omitted; an empty page legend is `[]`.

T2 must use `(channel.chip, stored ID)` as the lookup key. An absent entry is
**not permission to guess a generic letter**: use an unambiguous numeric ID/param
escape or the full `@` + 24-hex cell escape. `EF_NONE`, unused `EF_PORTAOFF`, unknown
IDs and ambiguous aliases have no entry. In particular NONE+nonzero parameter
must stay raw. The legend identifies the native parser spelling, not effect
compatibility, instrument validity, or musical applicability.

The bound is fixed: at most seven chip groups and 44 entries per group, at most
512 cells (12288 data characters), and 28 metadata objects. Even a conservative
24 bytes per legend entry and 100 bytes per channel leave the complete object
comfortably below 32 KiB. Snapshot and transport independently enforce the cap.

## Paging and failure semantics

Returned rows are `min(requested_end - row_start + 1, floor(512 / selected_count))`.
For 28 channels, pages have 18 rows / 504 cells (a final page may be shorter).
Continue with `ROW_START=next_row`, preserving the requested end and mask.
There is no automatic page aggregation. Each page is internally consistent under
the existing UI/document lock; **pages are not globally atomic**. Document ID
neither reserves content nor replaces `edit_context` before any write.

Errors have exactly `{"ok":false,"error":"CODE"}` plus LF:

| Code | Condition |
|---|---|
| `malformed` | Invalid positional syntax, decimal, hex mask, or framing |
| `out_of_range` | Invalid track/frame/range or nonexistent mask bit |
| `snapshot_failed` | Invalid zero/oversized dimensions or channel metadata, missing read, or invalid/oversized reply |
| `identity_failed` | Missing or invalid document identity |
| `unauthorized` | Token mismatch; no document callback |
| `not_loaded`, `busy` | Existing native loaded-document/UI-lock guards |
| `too_large` | Request exceeds the existing 256-byte cap |

Dimensions, address, range and **all selected metadata** are validated before any
cell read. Any failed cell read discards the whole page. No actions, history,
selection changes, instrument catalogs, macros, or writes are involved.

## Verification boundary

`tests/test_native_frame_matrix.py` compiles the production bridge and header-only
snapshot with a synthetic backing map. It compiles the exact native
`GetEffectFromChar` function extracted into temporary storage; unrelated
`Effects()` initialization is excluded because its constexpr/PCH assumptions do
not compile as standalone C++17 on the portable compiler. No modeled resolver is
substituted. Fixtures verify transport, byte fidelity, paging, metadata errors,
reply caps, and unchanged synthetic backing fingerprints/read/write counters.
The synthetic modified flag and counters do **not** prove native pattern
allocation behavior, MFC integration, lock timing, Windows compilation, or live
application support. Those require the explicitly deferred native build/live
acceptance under S2.
