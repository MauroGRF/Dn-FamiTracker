# Oscilloscope video from rendered WAVs

`tools/dnft_oscilloscope.py` turns a media job's rendered WAVs (one master plus
one file per channel) into an oscilloscope video with the bundled
[corrscope](https://github.com/corrscope/corrscope) 0.8.1. Layout, colors,
labels, time range and background are customizable, and the default layout
adapts to the channel count.

Rendering is slow (about real time or slower), so it runs as a detached
background task: `start(job, options)` returns at once and `status(job)` reports
progress. Both are plain Python functions; MCP tools wrap them.

## Job folder layout

Every file lives under the fixed media root `artifacts/agent-media/`
(override with `DNFT_MEDIA_ROOT`). Agents name a job, never a path.

```text
artifacts/agent-media/<job>/
  wav/master.wav             mixed audio (optional; muxed into the video)
  wav/00 - Pulse 1.wav       one file per channel, "NN - Name.wav", NN order
  assets/<image>.png|jpg     optional background images you place here
  video/<name>.yaml          corrscope config written by start()
  video/<name>-bg.png        generated gradient background (if requested)
  video/<name>.mp4           the rendered video
  tasks/oscilloscope.json    task state; tasks/oscilloscope.log holds output
```

## Start and status

```python
start('song', {'name': 'take-1', 'background': {'gradient': ['#0b0f1a', '#2a1240']}})
# {'job': 'song', 'video': 'take-1', 'status': 'running',
#  'config': 'song/video/take-1.yaml', 'output': 'song/video/take-1.mp4',
#  'channels': ['Pulse 1', 'Pulse 2', 'Triangle', 'Noise', 'DPCM']}

status('song')
# running -> {'job': 'song', 'kind': 'oscilloscope', 'status': 'running', 'started': ...}
# done    -> {..., 'status': 'done', 'exit_code': 0,
#             'video': {'path': 'song/video/take-1.mp4', 'bytes': 401733}}
# failed  -> {..., 'status': 'failed', 'exit_code': 4, 'log_tail': '...last 2000 chars...'}
```

- Only one oscilloscope task per job runs at a time; `start` while one is
  running raises `RuntimeError` and writes nothing.
- A run that exits 0 without producing the `.mp4` is reported as `failed`.
- Status `none` means no task was ever started for the job.
- Invalid options raise `ValueError`; a missing job, WAV folder, background
  image, `wine` or corrscope bundle raises `FileNotFoundError`.

## Options

All keys are optional. Unknown keys, wrong types and booleans given as numbers
are rejected; nothing is silently clamped.

| Option | Contract | Default |
|---|---|---|
| `name` | Video name, 1–48 chars of `a-z`, `0-9`, `-` (job-id style) | `video` |
| `width` | Integer 320–3840 | 1280 |
| `height` | Integer 240–2160 | 720 |
| `fps` | Integer `30` or `60` | 60 |
| `layout` | `{"orientation": "v"\|"h", "ncols": n}` or `{..., "nrows": n}`; exactly one of `ncols`/`nrows`, 1–8; orientation defaults to `v` | 1 column for up to 4 selected channels, else 2 columns |
| `line_width` | Number 0.5–6 | 1.5 |
| `amplification` | `"auto"`, a number 0.1–100 for every channel, or a list with one number per selected channel | `"auto"`: each channel's loud passages in the selected range fill about 90% of its cell (gain at most 40). This hides loudness differences between channels; use one number to keep them. The values used are returned by start |
| `channels` | Nonempty list of unique zero-based channel indices; given order is kept | all channels |
| `palette` | `nes` (distinct colors) or `mono` (one light color) | `nes` |
| `colors` | List of `#rrggbb`, one per selected channel; overrides `palette` | from palette |
| `labels` | List of strings (max 64 printable chars), one per selected channel | name from the WAV file |
| `label_size` | Integer 8–72 | 20 |
| `background` | See below | `#10131c` |
| `grid_color` | `#rrggbb` | `#24304a` |
| `midline_color` | `#rrggbb` | `#3a4560` |
| `begin_time` | Seconds, number ≥ 0 | 0 |
| `end_time` | Seconds, number > `begin_time`; omitted or null = end of audio | null |
| `include_master_audio` | Boolean; `true` requires `wav/master.wav` | `true` when `master.wav` exists |

Labels may contain spaces, quotes, colons and non-ASCII text; they are emitted
as escaped double-quoted YAML scalars.

### Background

| Form | Effect |
|---|---|
| `"#rrggbb"` | Solid background color |
| `{"gradient": ["#rrggbb", "#rrggbb"], "direction": "vertical"\|"horizontal"}` | Two-stop gradient rendered to `video/<name>-bg.png` at video size; direction defaults to `vertical` (top to bottom) |
| `{"image": "<file name>"}` | A `.png`, `.jpg` or `.jpeg` you placed in `<job>/assets/` |

Image names must be plain file names: no `/`, `\`, `..` prefixes, hidden
names or other extensions. The file and the `assets` folder must not be
symlinks and must stay inside the job.

## Requirements

- **Wine** on `PATH`. The bundle at `corrscope-0.8.1-win64/` is a Windows build.
- The runner sets `WINEPREFIX=artifacts/corrscope/wine-prefix` (dedicated,
  git-ignored), `WINEARCH=win64`, `WINEDEBUG=-all` and `WINEPATH` to the
  bundled `ffmpeg-6.0-essentials_build/.../bin` as a `Z:\...` path. Without
  `WINEPATH` corrscope fails with "FFmpeg+FFplay must be in PATH".
- The command is `wine corrscope.exe <name>.yaml -r <name>.mp4`, run from
  `<job>/video/`; config paths are relative to that folder (`../wav/...`).
- Tests replace `wine corrscope.exe` with `DNFT_CORRSCOPE_CMD`, a JSON list
  argv prefix (for example a fake renderer script).

## Limits

- Render speed is about real time or slower: a 3 s, 3-channel 720p clip took
  roughly 13–20 s. Long songs take minutes; poll `status`.
- Wine is required; there is no native Linux corrscope in the repo.
- The first Wine run initializes the prefix and is slower.
- Output is h264 video plus AAC audio from `master.wav` when included.
