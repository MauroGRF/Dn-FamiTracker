# Inspect one bounded frame page

`frame_matrix` captures a read-only, row-aligned page across selected channels in
one native document/UI lock. A 64-row, five-channel frame fits in **one capture**.
A native candidate for commit `837deb9a` has been compiled and downloaded; see
[Candidate build](#candidate-build). **Read-only live acceptance has passed**
through a fresh official SDK client; see [Live acceptance](#live-acceptance).
Prepared shortcuts target the new candidate. An old executable returns
`unknown_command`: request an updated tracker, never silently fall back to
per-channel reads.

## MCP quick path

Use the additive read-only tool `dnft_frame_matrix`; the previous 14 tools keep
all their existing schemas, annotations, results and transport budgets.

```json
{"track":0,"frame":0,"channels":[0,1,2,3,4]}
```

This selects five channels of one frame with the default matrix view. A 64×5
frame needs **one MCP call and one native request**, not 80 hidden reads. There
are no automatic instrument catalog/name, macro or other lookup calls.

| Argument | Contract |
|---|---|
| `track`, `frame` | Required strict integers, 0–63 / 0–255 |
| `row_start` | Strict integer 0–255; omitted means 0; null rejected |
| `row_end` | Strict integer 0–255; omitted or null means current last row |
| `channels` | Omitted/null means all; otherwise a nonempty list of unique strict integer indices 0–27, returned sorted |
| `format` | Exactly `"matrix"` (default) or `"raw"`; null rejected |

Booleans, strings/floats as indices, unknown arguments, empty/duplicate channel
lists, reversed rows and out-of-range values are rejected before transport when
locally decidable. Native document-relative bounds still apply: channels must
exist and explicit endpoints must fit the current pattern length. Nothing is
silently clamped. Nullable defaults are explicit in the SDK schema, not coercion.

Four endpoint examples (all rows inclusive and zero-based):

```json
{"track":0,"frame":0}
{"track":0,"frame":0,"row_end":15}
{"track":0,"frame":0,"row_start":16}
{"track":0,"frame":0,"row_start":16,"row_end":31}
```

For exact bytes instead of matrix text, add `"format":"raw"`. Both views contain
the native metadata, including `effect_legend`, channel patterns and `next_row`,
and a `snapshot` reminder about independent pages/identity/no reservation.
**Matrix adds only `matrix`; raw adds only `encoding` and `data`.** Neither view
duplicates the complete other view. Follow `next_row` explicitly, preserving the
end and channel selection; there is no automatic page aggregation or retry.

### Reading the matrix

One self-contained `Legend:` precedes the header and every returned row,
including empty rows. Rows are labeled `HEX[DEC]`, e.g. `0F[15]`. Headers identify
native channel index, chip/name from native ID, explicit ID and that channel's
frame pattern number in hex. IDs/names do not assume conventional channel order
or instrument validity. Instrument slots are hex, not catalog names.

```text
row HEX[DEC] | ch0 2A03/Pulse 1 id=0 pattern=07
00[0] | ... .. . ...
01[1] | C-4 00 F F06 hidden[2]=F07
```

Cells have note, instrument, volume, then **all four** effect slots. `...` note
means **no note**, not silence; `---` halt, `===` release, `^0`–`^3` echo. Only
canonical noise bytes (pitched note/octave encoding MIDI 16–31) use `0-#`–`F-#`,
with the label taken from the low four pitch bits. Other noise encodings,
including MIDI 0–15 aliases, are escaped rather than silently masked down. `..` is empty instrument
(64), `&&` hold (255), `.` empty volume (16), and `...` empty effect (NONE/0).
`hidden[n]=` explicitly marks each nonempty zero-based slot beyond
`effect_columns`. Omitted hidden slots are exactly 00/00 (ID/parameter); slots
with either a nonzero ID or nonzero parameter are always shown, even alongside
an `@` escape. Native/raw data still contains all four slots.
Volume zero and a no-note row remain visible; neither implies silence.

Effects use **only** the native `(chip,id)` legend, so an `H` is not guessed from
a generic alias table. Missing entries use `#ID:PP` (two-digit hex ID/parameter).
Unrecognized effect bytes, NONE with nonzero parameter, unknown notes, unusual
instrument/volume bytes, noncanonical noise and otherwise unrepresentable bytes
use `@` followed by the **complete 24 lowercase hex cell**, plus visible effects
and nonempty hidden tags. This escape is authoritative for all twelve bytes;
no partial note/instrument/volume normalization is displayed. Stored octaves on
NONE/HALT/RELEASE may be intentional retained editor data, not evidence of
corruption, and are preserved via escapes. Echo outside 0–3 is also escaped.

### Probe equivalent and errors

```sh
python3 tools/agent_bridge_probe.py frame_matrix 0 0 0 256 000001f
python3 tools/agent_bridge_probe.py --help
```

The probe uses native positional syntax and returns the validated **native raw
JSON**, not matrix text. Invalid positional input exits 2 before connecting;
success exits 0 with one JSON line on stdout and empty stderr. Native errors
exit 1 with their JSON on stdout; transport/validation failures exit 1 with empty
stdout and bounded diagnostics on stderr. On `unknown_command`, the probe also
explains on stderr that an updated tracker is required. The MCP tool reports:

> Frame matrix requires an updated tracker; the current executable may predate this command. No legacy fallback was attempted.

Malformed, duplicate-key (at any nesting), truncated, non-ASCII, wrongly framed,
oversized or inconsistent new replies are rejected. The adapter verifies exact
requested/resolved range and row-aligned pagination, dimensions, identity shape,
channel selection/order and metadata bounds, legend ordering/uniqueness/usage
on matching chips, and exact encoding/lowercase hex length. It does not duplicate
the native resolver: the returned legend is authoritative, not evidence of
musical effect compatibility. Unknown fields in new native replies are rejected;
legacy filtering and write rejection/unknown-outcome classifications are unchanged.

## Native request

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

The MCP renderer uses `(channel.chip, stored ID)` as the lookup key. An absent entry is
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
`tests/test_dnft_mcp_matrix.py` reuses that host/compiler setup through official
SDK stdio sessions and counted TCP proxies, and separately tests strict untrusted
reply validation, both views, labels/escapes, errors and probe stdout/stderr/exit.
The pure boundary/renderer lives in `tools/dnft_mcp_matrix.py`; dispatch and
transport integration remain in `tools/dnft_mcp.py` and `tools/agent_bridge_probe.py`.
The synthetic modified flag and counters do **not** prove native pattern
allocation behavior, MFC execution, lock timing or live application support.
Windows compilation has separate CI evidence below; live acceptance remains
pending under S2.

## Candidate build

[GitHub Actions run 46776487667](https://github.com/MauroGRF/Dn-FamiTracker/actions/runs/46776487667)
succeeded for exact source commit `837deb9acbf657fa8258b7807dc43a5b93721c08`:
cc65 plus all eight Windows builds (x64/Win32 × Release/Debug/ASAN-Release/ASAN-Debug).

The downloaded x64 Release candidate is:

```text
artifacts/mcp-frame-matrix/837deb9a/app/Dn-FamiTracker.exe
```

Its artifact ZIP was SHA-256 verified against GitHub's published digest; archive
paths were checked before extraction, and the executable was checked as x64
PE32+. Executable SHA-256:

```text
e445c1b3d39ef70f7719ce63ea6b55a345febb026bb322cb69a3d958df500d05
```

Local run metadata, artifact metadata and hashes are preserved in
`artifacts/mcp-frame-matrix/837deb9a/verification.json` and adjacent files.
The prior candidate and open application remain untouched. This proves
compilation and artifact integrity, **not live matrix correctness**. Read-only
acceptance on the user-opened owned module passed as recorded below; no claim
is made that the supplied file was a disposable copy.

## Desktop access and first live check

`tools/open_tracker_readonly.py` now targets candidate `837deb9a`. The existing
startup-only permission rules are unchanged: default is read-only, and only the
exact `--allow-write` option enables writes in the tracker child. Inherited bridge
settings are removed before the private project configuration is reused; desktop,
Wine and audio environment settings remain unchanged. No token appears in an
entry's command line and no write permission is persisted in configuration.

Two entries are prepared under `/home/mauro/Escritorio/instaladores`:

| Entry | Permission |
|---|---|
| `dnft-mcp-readonly.desktop` — **Dn-FamiTracker MCP (Read-only)** | Read-only; use this for acceptance |
| `dnft-mcp-edit.desktop` — **Dn-FamiTracker MCP (Editing enabled)** | Explicit native write opt-in |

They invoke the existing Python launcher directly, without a shell command or
new global configuration. Versioned sources are under `tools/desktop/*.desktop.in`;
installation replaces `@PYTHON@` and `@PROJECT_ROOT@` with absolute paths. Entries
are tied to this checkout location and must be regenerated if it moves. Linux may
require marking an entry as trusted/allowing launch before the first double-click;
that desktop interaction is not proof that the tracker has launched. Both installed
files passed `desktop-file-validate` and have mode `0755`. Setting the per-file
`metadata::trusted` attribute from this harness returned `not supported`; no global
settings or alternate desktop context were used to bypass it. If the desktop asks
for **Allow Launching**, that first-use action must be completed from the user's
session. Actual double-click behavior remains unverified until then.

1. Save or otherwise preserve any work in the old instance, then close it normally.
   Do not force-close it or launch over unsaved work.
2. Open **Read-only** from the requested folder and open a disposable copy of a
   module. Keep the original module untouched. No terminal command is required.
3. Confirm bridge status and `write_enabled: false`, then inspect full frame,
   beginning-to-row, row-to-end and bounded-range examples. Compare exact raw
   bytes and metadata and check the document modified state before/after.
4. Keep acceptance pending until actual new-executable replies are observed. If
   the MCP client has cached an old tool list, reload its connection separately;
   these entries open the tracker, not the client or an extra agent session.

The **Editing enabled** entry is available for later explicit editing sessions;
all holders of this bridge's credentials can write while that instance is enabled.
Do not use it for the initial read-only matrix acceptance. No native source changed
for these entries, so no additional application compilation or CI is required.

## Live acceptance

A fresh official SDK client discovered all 15 tools and successfully queried the
user-opened **Sandy Dunes** module in the running tracker with
`write_enabled: false`:

| View | Inclusive rows | Cells |
|---|---|---|
| Whole frame 0 | 0–63 | 320 |
| Beginning to endpoint | 0–15 | 80 |
| Start to end | 48–63 | 80 |
| Bounded range | 16–31 | 80 |

Each range matched the corresponding complete-frame rows. A separate raw view
returned all 320 exact cells, with no duplicate matrix payload; the first cell
matched `edit_context`. The matrix retained the first pulse channel's hidden
`400` effect and used the native chip-specific legend. Status and the complete
reference-cell context were identical before and after; `modified` was already
`true` at the successful run's baseline and stayed `true`. No writes, saves,
modified-flag resets or application restarts were performed.

An earlier attempt stopped **before any matrix query** because its assumption
that the document started unmodified no longer held. The corrected helper kept
all before/after equality checks and preserved the actual starting state; it did
not clear the flag or discard changes. The cause of the earlier flag transition
was not established.

The existing long-lived MCP connection still lacks the new tool in its inventory;
refresh/reconnect that server before expecting `dnft_frame_matrix` in that client.
The successful transient client reused the existing private configuration through
the normal server interface, without displaying credentials or changing config.
This live check did not establish whole-module byte equality, allocation/lock
latency, large-page behavior on a 28-channel real module, or edit/undo regressions.
Those must not be inferred from this read-only result.
