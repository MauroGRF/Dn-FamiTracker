# MCP audio analysis

Lets an agent check WAVs that the tracker rendered from its own module. It covers levels, clipping, silence, loudness over time, and detected notes per channel.

**This is signal analysis, not hearing.** The numbers can show that a note is out of tune, a channel is silent, or the mix is too hot. They cannot tell you whether the music sounds good, whether the timbre fits, or how a listener feels about it. Treat the report as evidence for checking what you wrote. It does not judge taste.

Implementation: `tools/dnft_audio_analysis.py`, which reuses the job folders and background tasks from `tools/dnft_media.py`. It uses only the standard library `wave` module and numpy, from the MCP venv in `tools/requirements-mcp.txt`.

## Job folder layout

Every file lives under the media root `artifacts/agent-media/` (tests override it with `DNFT_MEDIA_ROOT`). An agent names a job with an id (`a-z`, `0-9`, `-`, 1..48 chars), never a path.

```text
artifacts/agent-media/<job>/
  wav/master.wav            full mix (optional)
  wav/00 - Pulse 1.wav      one file per channel, "NN - Name.wav"
  wav/03 - Noise.wav
  analysis/report.json      written by the analysis task
  tasks/analysis.json       task state (running / done / failed)
  tasks/analysis.log        task stdout/stderr
```

Channel ids in options and reports are the **zero-based position** of the channel file in `NN` order. They are not the `NN` number itself. The master file has the id `"master"`.

## Async flow

Analysis can take seconds per channel, which is longer than an MCP call should block. It runs as a detached `dnft_media` task of kind `analysis`:

1. `start(job, options)` validates the options and the job's WAV files, then launches the task. It refuses with an error while an analysis of that job is still running. It removes any previous `report.json` and returns `{job, status: "running", options}`.
2. Poll `status(job)`. While the task works it returns `status: "running"`. A failure returns `status: "failed"` with the end of the log. When the task finishes it returns `status: "done"` plus a short `summary` per file: label, duration, peak and RMS dBFS, clipped sample count, silent percentage, event count, and the first 5 note events. A skipped pitch analysis shows its reason.
3. `report(job, channel=None, start=None, end=None, max_events=100)` reads `report.json` and returns a bounded slice:
   - with no `channel`, the summary of every file;
   - with a `channel` (an integer id or `"master"`), that file's levels, plus the clip ranges, silence ranges, loudness buckets (up to 200) and note events that overlap `[start, end)`.

   When more events than `max_events` match, the result has `truncated: true` and `next_start`. Call `report` again with `start=next_start` to page through the rest.

Throughput is roughly 10-15x realtime per pitched channel, so a 3-minute song takes about 10-15 s per channel. Level, silence and loudness metrics are much faster.

## Options (`start`)

The validation is strict: an unknown key, a wrong type or a value out of range is rejected before anything runs.

| Key | Default | Range | Meaning |
| --- | --- | --- | --- |
| `channels` | all | distinct zero-based ids | Subset of channel files to analyze. `master.wav` is always included when present. |
| `start` | `0` | 0..86400 s | Start of the analyzed window. |
| `end` | file end | > `start` | End of the analyzed window. |
| `bucket` | `0.5` | 0.1..5 s | Bucket size for loudness over time. |
| `min_event_ms` | `40` | 10..1000 (integer) | Shortest note event to keep. |
| `max_events` | `300` | 1..2000 (integer) | Most events stored per channel. Extra events set `truncated`. |
| `silence_db` | `-50` | -90..-20 dBFS | Threshold for silence, and the gate that decides whether a pitch frame is sounding. |

To analyze past a truncated event list, start a new analysis with `start` set to where the stored list stopped.

## Accepted audio

The tracker renders 8-bit or 16-bit PCM at the configured sample rate (usually 44100 or 48000 Hz), normally mono. The analysis accepts 8- and 16-bit PCM, in mono or stereo; stereo is averaged to mono. Any other format records an `error` for that file in the report, for example `unsupported 24-bit PCM`, and the other files are still analyzed.

## Metrics, and what they mean for a 2A03 mix

All times are seconds from the start of the file. Levels are dBFS: 0 is full scale, and digital silence is reported as `-120.0`.

| Metric | Field | How to read it |
| --- | --- | --- |
| Peak | `levels.peak_dbfs` | The loudest sample. On `master`, a peak near 0 leaves no headroom. |
| RMS | `levels.rms_dbfs` | Average energy. Compare channels with it to judge balance: a lead about 6 dB under the bass is buried. |
| Crest factor | `levels.crest_db` | Peak minus RMS. A square or pulse wave is about 0 dB, a sine about 3 dB, and percussive material is much higher. `null` when the file is silent. |
| Clipping | `clipping.count`, `clipping.ranges` | Samples at or above 0.999 of full scale. Clipped samples less than 10 ms apart merge into one range. On `master`, clipping means **the mix is too hot**: lower channel volumes, or check stacked expansion chips. |
| Silence | `silence.ranges`, `silence.percent` | Stretches of at least 0.25 s whose 10 ms RMS stays under `silence_db`. An unexpected silence on a channel usually means a missing note, an early note cut (`---`), volume 0, or a pattern that was not placed in the frame. |
| Loudness | `loudness.rms_dbfs` | RMS per bucket, starting at `loudness.start`. Use it to find sections that are too loud or too quiet, and fades. |
| Onsets | `onsets` (master only) | Number of energy rises of at least 6 dB, at least 50 ms apart. It is a rough measure of how busy the mix is, not a beat tracker. |
| Notes | `pitch.events` | Detected notes: `note` (tracker octave numbers: 440 Hz is `A-3`, `Source/SoundGen.cpp:538`, so a pulse note matches the pattern text at default tuning), `midi` (standard MIDI number: 440 Hz = 69), `start`, `end`, `cents` (mean offset from the nearest semitone), and `conf` (0..1). |

Channel-specific notes:

- **Pulse 1/2**: pitch is reliable at every duty cycle, including 12.5%. Volume envelopes appear in the loudness buckets. Short notes or arpeggios below `min_event_ms` are dropped, so lower it to see fast arpeggios (`0xy`).
- **Triangle**: it has no volume control, so its RMS stays constant while it plays. A note ends only on a note cut or a release. It uses the same period table as the pulse channels (`Source/SoundGen.cpp:552-553`), but its 32-step sequencer sounds **one octave below the written note**: a written `A-3` is detected as `A-2`. Subtract 12 from the written MIDI number before you compare. The 4-bit stepped waveform still yields a correct pitch.
- **Noise**: it has no musical pitch, so pitch analysis is skipped and the report has `pitch: null` with a reason. Use loudness and silence to check its rhythm.
- **DPCM**: sample playback, so pitch is skipped. Levels and silence still apply.
- **Master**: polyphonic, so pitch is skipped. Read the pitch of each channel file instead.
- **Expansion chips** (VRC6, FDS, N163, and others): analyzed like pitched channels. Detuned or unusual waveforms show up as a constant `cents` offset.

A steady `cents` offset across a channel usually comes from fine pitch (`Pxx`) or the hardware's period quantization, which is noticeable on high notes. Vibrato (`4xy`) or slides spread the cents and can split one written note into several events.

### How pitch is detected

The detector is YIN: a cumulative mean normalized difference over a window long enough for 27.5 Hz, with a 10 ms hop. It searches 27.5 Hz to 4.2 kHz, with threshold 0.15 and minimum confidence 0.8. A frame counts as sounding only when the RMS of the 20 ms around its center is above `silence_db`. That gate keeps event boundaries within about 10-20 ms of the real ones. Consecutive frames with the same nearest semitone merge into one event. Events shorter than `min_event_ms` are dropped. Two events of the same note separated by a gap no longer than `min_event_ms` merge into one.

## Comparing detected events with written notes

Read the written cells with `dnft_frame_matrix` / `dnft_pattern_rows`, convert each row to seconds, then match the times against `pitch.events`.

The row duration comes from the tempo accumulator in `Source/SoundGen.cpp`:

- `SetupSpeed()` (lines 1908-1918): with tempo `T` and speed `S`, each tick subtracts `TempoDecrement = (T * 24) / S`, and `TempoRemainder = (T * 24) % S`.
- `UpdatePlayer()` (lines 2578-2582): whenever the accumulator reaches 0, it adds `60 * F - TempoRemainder`, where `F` is the frame (tick) rate, and the next row is fetched (line 1986).
- `F` is `CFamiTrackerDoc::GetFrameRate()` (`Source/FamiTrackerDoc.cpp:3604-3610`): 60 for NTSC, 50 for PAL, or the custom engine speed.

So a row lasts `60 * F / (24 * T / S)` ticks, which works out to:

```text
row_seconds = 2.5 * S / T          (tempo T != 0; independent of the frame rate)
row_seconds = S / F                (tempo 0 = fixed tick mode: S ticks per row)
```

At the default 150 / 6 this is 0.1 s per row; `GetTempo()` (lines 1921-1935) reports it as `T * 6 / S` = 150 BPM. Rows start on whole ticks, so a single row can be up to one tick (1/60 s on NTSC) early or late. The average is exact.

A row's start time, measured from the start of the render, is the sum of the durations of all rows played before it. With a constant tempo and speed, and no `Bxx`/`Cxx`/`Dxx` jumps:

```text
t(frame f, row r) = (f * rows_per_frame + r) * 2.5 * S / T
```

Re-accumulate from that point whenever an `Fxx` effect changes the speed or tempo (lines 2158-2166: a value `>= speed split point` sets the tempo, a lower one sets the speed) or a groove changes the speed for each row. On the triangle channel, compare against the written note minus one octave. Allow about ±20 ms for detection, plus one tick, when you match a written note to an event. A written note with no matching event means the note did not sound. Check volume, instrument, and whether the channel is muted.

## Limits

- Analysis only. No playback, no perceptual or aesthetic judgement.
- Only one note at a time per channel. Chords inside one file, such as `master` or arpeggios faster than `min_event_ms`, are not split into separate notes.
- Pitch range 27.5 Hz..4.2 kHz. Higher or lower notes are not detected.
- Report bounds: up to `max_events` events per file (at most 2000), 100 clip and 100 silence ranges (`truncated` flags), 2000 loudness buckets. `report` returns at most 200 buckets and `max_events` events per call.
- Only 8- and 16-bit PCM WAV files.
