#!/usr/bin/env python3
"""Signal analysis of WAVs the tracker rendered into a media job (not hearing).

Per file (master.wav and every "NN - Name.wav" channel): format, peak/RMS/crest,
clipping, silence ranges, loudness over time and, for pitched channels, YIN f0
frames grouped into tracker-style note events. The analysis runs as a detached
dnft_media task (kind "analysis") that writes <job>/analysis/report.json;
start/status/report give MCP tools a compact, bounded view of it.

Usage as task: dnft_audio_analysis.py JOB OPTIONS_JSON
"""
import json
import math
import os
import sys
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dnft_media as media  # noqa: E402

KIND = 'analysis'
FLOOR_DB = -120.0
CLIP_LEVEL = 0.999
CLIP_MERGE_GAP = 0.01        # seconds between clipped samples still counted as one range
SILENCE_MIN = 0.25           # seconds below silence_db to report a silence range
SILENCE_WINDOW = 0.01        # RMS window for silence detection
GATE_WINDOW = 0.02           # RMS window deciding whether a pitch frame is sounding
HOP = 0.01                   # pitch frame hop
F_MIN, F_MAX = 27.5, 4200.0  # pitch search range (tracker A--1 .. above C-7)
YIN_THRESHOLD = 0.15
MIN_CONFIDENCE = 0.8
MAX_RANGES = 100
MAX_BUCKETS = 2000
SUMMARY_EVENTS = 5
NO_PITCH = (('noise', 'Noise channel: unpitched by design'), ('dpcm', 'DPCM channel: sample playback, not tracked'))
NAMES = ('C-', 'C#', 'D-', 'D#', 'E-', 'F-', 'F#', 'G-', 'G#', 'A-', 'A#', 'B-')
DEFAULTS = {'channels': None, 'start': 0.0, 'end': None, 'bucket': 0.5,
            'min_event_ms': 40, 'max_events': 300, 'silence_db': -50.0}


# ---------------------------------------------------------------- validation

def _number(options, key, low, high, integer=False):
    value = options[key]
    kinds = (int,) if integer else (int, float)
    if type(value) not in kinds or (isinstance(value, float) and not math.isfinite(value)):
        raise ValueError(f'{key} must be {"an integer" if integer else "a number"}')
    if not low <= value <= high:
        raise ValueError(f'{key} must be between {low} and {high}')
    return value if integer else float(value)


def validate_options(options):
    """Return normalized options; unknown keys and out-of-range values raise ValueError."""
    if not isinstance(options, dict):
        raise ValueError('options must be an object')
    unknown = sorted(set(options) - set(DEFAULTS))
    if unknown:
        raise ValueError(f'unknown option(s): {", ".join(unknown)}; allowed: {", ".join(DEFAULTS)}')
    result = dict(DEFAULTS, **options)
    channels = result['channels']
    if channels is not None:
        if (type(channels) is not list or not channels
                or any(type(c) is not int or c < 0 for c in channels) or len(set(channels)) != len(channels)):
            raise ValueError('channels must be a non-empty list of distinct zero-based channel indexes')
    result['start'] = _number(result, 'start', 0, 86400)
    if result['end'] is not None:
        result['end'] = _number(result, 'end', 0, 86400)
        if result['end'] <= result['start']:
            raise ValueError('end must be greater than start')
    result['bucket'] = _number(result, 'bucket', 0.1, 5)
    result['min_event_ms'] = _number(result, 'min_event_ms', 10, 1000, integer=True)
    result['max_events'] = _number(result, 'max_events', 1, 2000, integer=True)
    result['silence_db'] = _number(result, 'silence_db', -90, -20)
    return result


def _select(job, options):
    """List (id, label, path) of files to analyze; channel ids index the NN-sorted channel files."""
    inventory = media.wav_inventory(job)
    channels = inventory['channels']
    wanted = options['channels'] if options['channels'] is not None else range(len(channels))
    bad = [c for c in wanted if c >= len(channels)]
    if bad:
        raise ValueError(f'channel index {bad[0]} out of range; job has {len(channels)} channel files (0..{len(channels) - 1})')
    files = [('master', 'Master', inventory['master'])] if inventory['master'] else []
    return files + [(c, media.channel_label(channels[c]), channels[c]) for c in wanted]


# ---------------------------------------------------------------- reading

def read_wav(path):
    """Return (mono samples in -1..1, per-frame abs peak over channels, rate, format); bad formats raise ValueError."""
    try:
        with wave.open(str(path), 'rb') as src:
            rate, nch, width, frames = src.getframerate(), src.getnchannels(), src.getsampwidth(), src.getnframes()
            raw = src.readframes(frames)
    except (wave.Error, EOFError) as exc:
        raise ValueError(f'unreadable WAV ({exc}); expected 8-bit or 16-bit PCM') from exc
    if width not in (1, 2):
        raise ValueError(f'unsupported {8 * width}-bit PCM; expected 8-bit or 16-bit PCM (the tracker render format)')
    if nch not in (1, 2):
        raise ValueError(f'unsupported channel count {nch}; expected mono or stereo')
    if width == 1:
        data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float64) - 128.0) / 128.0
    else:
        data = np.frombuffer(raw, dtype='<i2').astype(np.float64) / 32768.0
    data = data[:len(data) - len(data) % nch].reshape(-1, nch)
    peak = np.max(np.abs(data), axis=1) if len(data) else np.zeros(0)
    mono = data.mean(axis=1)
    fmt = {'sample_rate': rate, 'channels': nch, 'sample_width': width, 'duration': round(len(mono) / rate, 3)}
    return mono, peak, rate, fmt


# ---------------------------------------------------------------- metrics

def _db(value):
    return round(max(FLOOR_DB, 20 * math.log10(value)) if value > 0 else FLOOR_DB, 1)


def _t(seconds):
    return round(float(seconds), 3)


def _window_rms(x, size):
    """RMS of consecutive non-overlapping windows of `size` samples (last partial window included)."""
    if not len(x):
        return np.zeros(0)
    count = -(-len(x) // size)
    padded = np.zeros(count * size)
    padded[:len(x)] = x
    lengths = np.full(count, size)
    lengths[-1] = len(x) - (count - 1) * size
    return np.sqrt((padded.reshape(count, size) ** 2).sum(axis=1) / lengths)


def _runs(mask):
    """(start, stop) index pairs of True runs."""
    edges = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return list(zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1)))


def _capped(ranges):
    return {'ranges': ranges[:MAX_RANGES], 'truncated': len(ranges) > MAX_RANGES}


def levels(x):
    if not len(x):
        return {'peak_dbfs': FLOOR_DB, 'rms_dbfs': FLOOR_DB, 'crest_db': None}
    peak, rms = float(np.max(np.abs(x))), float(np.sqrt(np.mean(x ** 2)))
    return {'peak_dbfs': _db(peak), 'rms_dbfs': _db(rms),
            'crest_db': round(20 * math.log10(peak / rms), 1) if rms > 0 else None}


def clipping(peak, rate, offset):
    hits = np.flatnonzero(peak >= CLIP_LEVEL)
    ranges = []
    if len(hits):
        breaks = np.flatnonzero(np.diff(hits) > CLIP_MERGE_GAP * rate)
        starts = np.concatenate([[hits[0]], hits[breaks + 1]])
        ends = np.concatenate([hits[breaks], [hits[-1]]])
        ranges = [[_t(offset + s / rate), _t(offset + (e + 1) / rate)] for s, e in zip(starts, ends)]
    return dict({'count': int(len(hits))}, **_capped(ranges))


def silence(x, rate, offset, threshold_db):
    size = max(1, int(round(SILENCE_WINDOW * rate)))
    rms = _window_rms(x, size)
    quiet = rms < 10 ** (threshold_db / 20)
    ranges, covered = [], 0
    for a, b in _runs(quiet):
        start, end = a * size, min(len(x), b * size)
        if (end - start) / rate >= SILENCE_MIN:
            ranges.append([_t(offset + start / rate), _t(offset + end / rate)])
            covered += end - start
    percent = round(100.0 * covered / len(x), 1) if len(x) else 100.0
    return dict({'percent': percent}, **_capped(ranges))


def loudness(x, rate, offset, bucket):
    values = [_db(v) for v in _window_rms(x, max(1, int(round(bucket * rate))))]
    return {'bucket': bucket, 'start': _t(offset), 'rms_dbfs': values[:MAX_BUCKETS],
            'truncated': len(values) > MAX_BUCKETS}


def onsets(x, rate, threshold_db):
    """Count energy rises of >= 6 dB over 10 ms windows above the silence threshold, >= 50 ms apart."""
    rms = _window_rms(x, max(1, int(round(0.01 * rate))))
    db = 20 * np.log10(np.maximum(rms, 1e-12))
    count, last = 0, -10
    for i in range(1, len(db)):
        base = db[max(0, i - 5):i].min()
        if db[i] > threshold_db and db[i] - base >= 6 and i - last >= 5:
            count, last = count + 1, i
    return count


# ---------------------------------------------------------------- pitch

def note_name(midi):
    """Name with the tracker's octave numbers, where 440 Hz is A-3: 69 -> "A-3"."""
    return f'{NAMES[midi % 12]}{midi // 12 - 2}'


def yin_track(x, rate, threshold_db):
    """Return frame times (s, relative to x), f0 (Hz, nan when unvoiced) and confidence per frame."""
    hop = max(1, int(round(HOP * rate)))
    tau_min, tau_max = max(2, int(rate / F_MAX)), int(math.ceil(rate / F_MIN))
    width = tau_max
    length = width + tau_max + 2
    centers = np.arange(0, len(x), hop)
    f0 = np.full(len(centers), np.nan)
    conf = np.zeros(len(centers))
    if not len(centers):
        return centers / rate, f0, conf
    gate = max(1, int(round(GATE_WINDOW * rate)))
    energy = np.concatenate([[0.0], np.cumsum(x ** 2)])
    lo, hi = np.clip(centers - gate // 2, 0, len(x)), np.clip(centers + gate // 2, 0, len(x))
    rms = np.sqrt((energy[hi] - energy[lo]) / gate)
    voiced = np.flatnonzero(rms >= 10 ** (threshold_db / 20))
    padded = np.concatenate([np.zeros(width), x, np.zeros(length)])
    frames_view = np.lib.stride_tricks.sliding_window_view(padded, length)
    nfft = 1 << int(math.ceil(math.log2(length + width)))
    taus = np.arange(tau_max + 1)
    for chunk in range(0, len(voiced), 256):
        idx = voiced[chunk:chunk + 256]
        # Frame starts width/2 before its center, so the analysis part [0, width) is centered on it.
        frames = frames_view[centers[idx] + width - width // 2]
        head = frames[:, :width]
        corr = np.fft.irfft(np.conj(np.fft.rfft(head, nfft)) * np.fft.rfft(frames, nfft), nfft)[:, :tau_max + 1]
        squares = np.concatenate([np.zeros((len(idx), 1)), np.cumsum(frames ** 2, axis=1)], axis=1)
        e_tau = squares[:, taus + width] - squares[:, taus]
        diff = np.maximum(squares[:, width:width + 1] + e_tau - 2 * corr, 0)
        diff[:, 0] = 0
        running = np.cumsum(diff[:, 1:], axis=1)
        cmnd = np.ones_like(diff)
        cmnd[:, 1:] = np.where(running > 0, diff[:, 1:] * taus[1:] / np.where(running > 0, running, 1), 1)
        for row, frame in enumerate(idx):
            curve = cmnd[row]
            below = np.flatnonzero(curve[tau_min:tau_max] < YIN_THRESHOLD)
            if not len(below):
                continue
            tau = tau_min + below[0]
            while tau + 1 < tau_max and curve[tau + 1] < curve[tau]:
                tau += 1
            a, b, c = curve[tau - 1], curve[tau], curve[tau + 1]
            denom = a - 2 * b + c
            shift = 0.5 * (a - c) / denom if denom > 0 else 0.0
            confidence = 1 - b
            if confidence >= MIN_CONFIDENCE:
                f0[frame], conf[frame] = rate / (tau + shift), confidence
    return centers / rate, f0, conf


def pitch_events(x, rate, offset, options):
    times, f0, conf = yin_track(x, rate, options['silence_db'])
    midi_float = np.where(np.isnan(f0), np.nan, 69 + 12 * np.log2(np.where(np.isnan(f0), 440, f0) / 440))
    nearest = np.where(np.isnan(midi_float), -1, np.round(np.nan_to_num(midi_float))).astype(int)
    half, raw = HOP / 2, []
    boundaries = np.flatnonzero(np.diff(nearest)) + 1
    for a, b in zip(np.concatenate([[0], boundaries]), np.concatenate([boundaries, [len(nearest)]])):
        if len(nearest) and nearest[a] >= 0:
            raw.append([int(nearest[a]), max(0.0, times[a] - half), min(len(x) / rate, times[b - 1] + half), a, b])
    minimum = options['min_event_ms'] / 1000
    kept = []
    for event in (e for e in raw if e[2] - e[1] >= minimum):
        if kept and kept[-1][0] == event[0] and event[1] - kept[-1][2] <= minimum:
            kept[-1][2], kept[-1][4] = event[2], event[4]  # same note around a dropped glitch
        else:
            kept.append(event)
    events = []
    for midi, start, end, a, b in kept:
        mask = nearest[a:b] == midi
        events.append({'note': note_name(midi), 'midi': midi, 'start': _t(offset + start), 'end': _t(offset + end),
                       'cents': int(round(100 * float(np.mean(midi_float[a:b][mask] - midi)))),
                       'conf': round(float(np.mean(conf[a:b][mask])), 2)})
    cap = options['max_events']
    return {'events': events[:cap], 'truncated': len(events) > cap}


# ---------------------------------------------------------------- per file / job

def analyze_file(file_id, label, path, options):
    entry = {'id': file_id, 'label': label, 'file': path.name}
    try:
        x, peak, rate, fmt = read_wav(path)
    except ValueError as exc:
        entry['error'] = str(exc)
        return entry
    first = min(len(x), int(round(options['start'] * rate)))
    last = len(x) if options['end'] is None else min(len(x), int(round(options['end'] * rate)))
    x, peak, offset = x[first:last], peak[first:last], first / rate
    entry.update(format=fmt, window=[_t(offset), _t(offset + len(x) / rate)], levels=levels(x),
                 clipping=clipping(peak, rate, offset), silence=silence(x, rate, offset, options['silence_db']),
                 loudness=loudness(x, rate, offset, options['bucket']))
    reason = 'master mix is polyphonic; read pitch per channel' if file_id == 'master' else next(
        (why for key, why in NO_PITCH if key in label.lower()), None)
    if file_id == 'master':
        entry['onsets'] = onsets(x, rate, options['silence_db'])
    if reason:
        entry.update(pitch=None, pitch_skipped=reason)
    else:
        entry['pitch'] = pitch_events(x, rate, offset, options)
    return entry


def report_path(job):
    return media.job_dir(job) / 'analysis' / 'report.json'


def analyze_job(job, options):
    """Analyze the selected files of a job, write analysis/report.json and return the report."""
    files = _select(job, options)
    report = {'version': 1, 'job': job, 'options': options,
              'files': [analyze_file(i, label, path, options) for i, label, path in files]}
    path = report_path(job)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(report, separators=(',', ':')))
    os.replace(temp, path)
    return report


# ---------------------------------------------------------------- MCP-facing API

def _load(job):
    path = report_path(job)
    if not path.is_file():
        raise FileNotFoundError(f'job {job!r} has no analysis report; run start first and wait for status "done"')
    return json.loads(path.read_text())


def _summary(entry):
    if 'error' in entry:
        return {'id': entry['id'], 'label': entry['label'], 'error': entry['error']}
    pitch = entry.get('pitch')
    result = {'id': entry['id'], 'label': entry['label'], 'duration': entry['format']['duration'],
              'peak_dbfs': entry['levels']['peak_dbfs'], 'rms_dbfs': entry['levels']['rms_dbfs'],
              'clipped': entry['clipping']['count'], 'silent_pct': entry['silence']['percent']}
    if pitch is None:
        result['pitch_skipped'] = entry['pitch_skipped']
    else:
        result.update(events=len(pitch['events']), events_truncated=pitch['truncated'],
                      first_events=pitch['events'][:SUMMARY_EVENTS])
    if 'onsets' in entry:
        result['onsets'] = entry['onsets']
    return result


def start(job, options):
    """Validate options and files, then launch the detached analysis task (single flight per job)."""
    options = validate_options(options)
    _select(job, options)
    if media.task_status(job, KIND)['status'] == 'running':
        raise RuntimeError(f'{KIND} task already running for job {job!r}')
    report_path(job).unlink(missing_ok=True)
    script = Path(__file__).resolve()
    state = media.start_task(job, KIND, [sys.executable, script, job, json.dumps(options)],
                             cwd=str(script.parent), outputs=[report_path(job)])
    return {'job': job, 'status': state['status'], 'options': options}


def status(job):
    state = media.task_status(job, KIND)
    result = {key: state[key] for key in ('job', 'status', 'exit_code', 'error') if state.get(key) is not None}
    if state['status'] == 'failed':
        result['log_tail'] = state.get('log_tail', '')[-600:]
    elif state['status'] == 'done':
        report = _load(job)
        result['summary'] = [_summary(entry) for entry in report['files']]
    return result


def _overlapping(ranges, start, end):
    return [r for r in ranges if r[1] > start and (end is None or r[0] < end)]


def report(job, channel=None, start=None, end=None, max_events=100):
    """Bounded slice of report.json: all-file summary, or one file's events/ranges within [start, end)."""
    if type(max_events) is not int or not 1 <= max_events <= 2000:
        raise ValueError('max_events must be an integer between 1 and 2000')
    for key, value in (('start', start), ('end', end)):
        if value is not None and (type(value) not in (int, float) or not 0 <= value <= 86400):
            raise ValueError(f'{key} must be a number of seconds between 0 and 86400')
    if start is not None and end is not None and end <= start:
        raise ValueError('end must be greater than start')
    data = _load(job)
    if channel is None:
        return {'job': job, 'options': data['options'], 'files': [_summary(e) for e in data['files']]}
    entry = next((e for e in data['files'] if e['id'] == channel and type(channel) is type(e['id'])), None)
    if entry is None:
        ids = [e['id'] for e in data['files']]
        raise ValueError(f'channel {channel!r} not in report; available: {ids}')
    if 'error' in entry:
        return {'id': entry['id'], 'label': entry['label'], 'error': entry['error']}
    low = 0.0 if start is None else float(start)
    result = {'id': entry['id'], 'label': entry['label'], 'format': entry['format'], 'levels': entry['levels'],
              'clipped': entry['clipping']['count'],
              'clip_ranges': _overlapping(entry['clipping']['ranges'], low, end),
              'silence_ranges': _overlapping(entry['silence']['ranges'], low, end)}
    loud = entry['loudness']
    step = loud['bucket']
    values = [(loud['start'] + i * step, v) for i, v in enumerate(loud['rms_dbfs'])]
    values = [(t, v) for t, v in values if t + step > low and (end is None or t < end)][:200]
    result['loudness'] = {'bucket': step, 'start': _t(values[0][0]) if values else None,
                          'rms_dbfs': [v for _, v in values]}
    if entry.get('pitch') is None:
        result['pitch_skipped'] = entry.get('pitch_skipped')
        return result
    events = _overlapping_events(entry['pitch']['events'], low, end)
    result['events'] = events[:max_events]
    result['truncated'] = len(events) > max_events
    if result['truncated']:
        result['next_start'] = events[max_events]['start']
    result['analysis_truncated'] = entry['pitch']['truncated']
    return result


def _overlapping_events(events, start, end):
    return [e for e in events if e['end'] > start and (end is None or e['start'] < end)]


def _main(argv):
    if len(argv) != 2:
        sys.exit('usage: dnft_audio_analysis.py JOB OPTIONS_JSON')
    job, options = media.job_id(argv[0]), validate_options(json.loads(argv[1]))
    report_data = analyze_job(job, options)
    print(json.dumps([_summary(e) for e in report_data['files']]))
    return 0


if __name__ == '__main__':
    sys.exit(_main(sys.argv[1:]))
