# WAV render from MCP

Agents can render the open module to WAV without any dialog: one `master.wav`
plus one file per channel, the same result as the GUI "separate channel
export". The files land in a media job folder that the oscilloscope and audio
analysis tools read unchanged.

> Native runtime proof is pending the next native Windows build. The parser,
> validation and state machine are covered by portable host tests
> (`tests/test_native_render.py`); the MFC host (CSoundGen, view mutes, Win32
> folders) is only compiled and exercised by that build.

## Flow

1. Read `document_id` from `dnft_frame_context`, `dnft_frame_matrix` or
   `dnft_edit_context`.
2. `dnft_render_wav(track, document_id, job, mode, amount)` validates, starts
   the first file and returns at once with the planned file list.
3. Poll `dnft_render_status()` (about once per second) until `state` is `done`
   or `failed`.
4. Call `dnft_oscilloscope_start` or `dnft_audio_analysis_start` with the same
   `job`; `dnft_media_jobs` lists it.

Rendering is asynchronous because the bridge closes each connection two
seconds after accepting it and the adapter waits at most four seconds per
call. The tracker advances the render from its 50 ms bridge timer on the UI
thread and never blocks waiting for audio.

## Output folder and names

```text
<media root>/<job>/wav/master.wav            all channels audible
<media root>/<job>/wav/00 - Pulse 1.wav      only channel 0 audible
<media root>/<job>/wav/01 - Pulse 2.wav      only channel 1 audible
...
```

- The media root is the one `tools/dnft_media.py` uses: `artifacts/agent-media`
  (or `DNFT_MEDIA_ROOT`). `tools/launch_dnft_mcp.py` creates it and passes its
  Wine path (`Z:\...`) to the tracker only, as `DNFT_AGENT_MEDIA_DIR`. The
  tracker reads it once at startup. Requests never carry a path.
- `NN` is the zero-based tracker channel index (two digits). The GUI export
  numbers from 01; the agent export uses the index so `NN` matches the
  `channels` indices of the media tools.
- Channel names keep printable ASCII; Windows-reserved characters, other bytes
  and trailing dots or spaces become `_`, and names are cut at 32 characters.
- Rendering a job again first deletes only that job's `master.wav` and
  `NN - *.wav` files. Nothing else is deleted and nothing recursively.
  Symbolic links or junctions for the job or `wav` folder fail with
  `io_failed`.

## Bridge verbs

`render_wav TRACK loops|seconds AMOUNT DOCUMENT_ID JOB`

| Field | Rule |
|---|---|
| `TRACK` | explicit track; the user's selected track is not changed |
| `loops AMOUNT` | play the song 1..16 times (`SONG_LOOP_LIMIT`) |
| `seconds AMOUNT` | 1..600 seconds (`SONG_TIME_LIMIT`) |
| `DOCUMENT_ID` | 32 lowercase hex; must match the open module |
| `JOB` | `[a-z0-9][a-z0-9-]{0,47}` |

Reply:

```json
{"ok":true,"protocol":1,"job":"song-1","state":"rendering","track":0,
 "mode":"loops","amount":1,"file_count":4,
 "files":["master.wav","00 - Pulse 1.wav","01 - Pulse 2.wav","02 - Triangle.wav"]}
```

`render_status` (no arguments) replies:

```json
{"ok":true,"protocol":1,"state":"rendering","job":"song-1",
 "file_index":1,"file_count":4,"current":"00 - Pulse 1.wav","error":null}
```

| `state` | Meaning |
|---|---|
| `idle` | nothing rendered since startup (`job` null, counts 0) |
| `rendering` | file `file_index` (zero-based) of `file_count` is rendering |
| `done` | all files written; `file_index` equals `file_count` |
| `failed` | stopped at `current`; `error` is `io_failed` or `cancelled` |

The MCP tools add `wav_dir`, the job's WAV folder as seen by the adapter.

## Errors

Checked in this order, before anything is written:

| Code | Cause |
|---|---|
| `malformed` | grammar (fields, decimals, mode word, identity, job id) |
| `busy` | a render is already running |
| `not_loaded` | no module open |
| `media_unavailable` | no valid `DNFT_AGENT_MEDIA_DIR`, or the folder is missing |
| `out_of_range` | track or amount outside the limits |
| `identity_failed` / `conflict` | the open module's identity is unavailable / differs |
| `busy` | the tracker is playing or a modal dialog is open (playback is never stopped) |
| `snapshot_failed` | channel count outside 1..28 |
| `io_failed` | job or `wav` folder could not be created or cleaned, or the first file could not be opened |

A `failed` status with `io_failed` means a later file could not be opened;
`cancelled` means the module was closed or replaced, or the editor window was
destroyed, during the render.

## While it renders

- Document writes (`set_pitch`, `set_cell`, `set_cells`, `set_frame_pattern`,
  `insert_frame`, `edit_frames`) reply `busy`; reads and `status` keep working.
- The editor window ignores input, like it does under the GUI progress dialog,
  and the status bar shows `Agent WAV render k/N: <file>`. There is no cancel
  command; the limits above bound the duration.
- Files render one after another (the sound generator holds one wave file at a
  time). Completion of each file is `CSoundGen::IsRendering()` turning false,
  read under the generator lock like `CWavProgressDlg`.
- A failed file open returns an error instead of the GUI's modal message box
  (`RenderToFile(..., ReportErrors = false)`); the GUI export is unchanged.

## Channel mutes

Before the first file the tracker saves every channel's mute state. The master
pass unmutes all channels; each channel pass mutes all but that channel. When
the render ends, whether `done`, `failed` or `cancelled`, the saved mute state
is restored exactly. (The GUI export instead unmutes everything at the end.)

## Permission

Rendering does not modify the song, so it works in read-only sessions too
(no `--allow-write`). It still needs the media folder from the launcher, which
only the tracker process receives. Any bridge credential holder can render
into that folder; output is confined to `<media root>/<job>/wav/`.
