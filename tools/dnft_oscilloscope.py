#!/usr/bin/env python3
"""Turn a media job's rendered WAVs into a corrscope oscilloscope video.

The bundled corrscope 0.8.1 is a Windows build, so it runs under Wine with the
bundled ffmpeg on WINEPATH. Rendering is roughly real time or slower, so
`start` launches a detached dnft_media task and `status` reports on it.
The YAML is emitted as text and gradient backgrounds as PNG; numpy is only
needed to measure automatic per-channel amplification.
"""
import json
import os
import re
import shutil
import struct
import zlib
from pathlib import Path

import dnft_media as media

KIND = 'oscilloscope'
BUNDLE = media.REPO / 'corrscope-0.8.1-win64'
WINE_PREFIX = media.REPO / 'artifacts' / 'corrscope' / 'wine-prefix'
FFMPEG_BIN = BUNDLE / 'ffmpeg-6.0-essentials_build' / 'ffmpeg-6.0-essentials_build' / 'bin'
COLOR = re.compile(r'#[0-9a-fA-F]{6}')
IMAGE_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}\.(?:png|jpg|jpeg)', re.IGNORECASE)
PALETTES = {
    'nes': ['#ff6b6b', '#4dd6ff', '#ffd24d', '#69db7c', '#da77f2', '#ffa94d', '#748ffc', '#f783ac'],
    'mono': ['#e8f0ff'],
}
PITCH_COLORS = ['#ff8189', '#ff9155', '#ffba37', '#f7ff52', '#95ff85', '#16ffc1',
                '#00ffff', '#4dccff', '#86acff', '#b599ff', '#ed96ff', '#ff87ca']
OPTION_KEYS = {'name', 'width', 'height', 'fps', 'layout', 'line_width', 'background', 'grid_color',
               'midline_color', 'palette', 'colors', 'labels', 'channels', 'begin_time', 'end_time',
               'label_size', 'include_master_audio', 'amplification'}
AUTO_LEVEL = 0.9  # Fraction of the half cell that loud passages reach with automatic gain.
MAX_AUTO_GAIN = 40.0


# validation ---------------------------------------------------------------

def _int(options, key, low, high, default):
    value = options.get(key, default)
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f'{key} must be an integer {low}..{high}')
    return value


def _number(value, key, low=None, high=None):
    if type(value) not in (int, float) or value != value:
        raise ValueError(f'{key} must be a number')
    if (low is not None and value < low) or (high is not None and value > high):
        raise ValueError(f'{key} must be within {low}..{high}')
    return value


def _color(value, key):
    if type(value) is not str or COLOR.fullmatch(value) is None:
        raise ValueError(f'{key} must be a "#rrggbb" color')
    return value.lower()


def _layout(value, count):
    if value is None:
        return {'orientation': 'v', 'ncols': 1 if count <= 4 else 2}
    if type(value) is not dict or not set(value) <= {'orientation', 'ncols', 'nrows'}:
        raise ValueError('layout must be an object with orientation and exactly one of ncols/nrows')
    keys = [k for k in ('ncols', 'nrows') if k in value]
    if len(keys) != 1:
        raise ValueError('layout needs exactly one of ncols or nrows')
    orientation = value.get('orientation', 'v')
    if orientation not in ('v', 'h'):
        raise ValueError('layout.orientation must be "v" or "h"')
    return {'orientation': orientation, keys[0]: _int(value, keys[0], 1, 8, None)}


def _background(value):
    if type(value) is str:
        return _color(value, 'background')
    if type(value) is dict and set(value) <= {'gradient', 'direction'} and 'gradient' in value:
        stops = value['gradient']
        if type(stops) is not list or len(stops) != 2:
            raise ValueError('background.gradient must be a list of two "#rrggbb" colors')
        direction = value.get('direction', 'vertical')
        if direction not in ('vertical', 'horizontal'):
            raise ValueError('background.direction must be "vertical" or "horizontal"')
        return {'gradient': [_color(c, 'background.gradient') for c in stops], 'direction': direction}
    if type(value) is dict and set(value) == {'image'}:
        name = value['image']
        if type(name) is not str or IMAGE_NAME.fullmatch(name) is None:
            raise ValueError('background.image must be a plain .png/.jpg/.jpeg file name in the job assets folder')
        return {'image': name}
    raise ValueError('background must be a color, {"gradient": [...], "direction": ...} or {"image": name}')


def _per_channel(options, key, count, check):
    value = options[key]
    if type(value) is not list or len(value) != count:
        raise ValueError(f'{key} must be a list with one entry per selected channel ({count})')
    return [check(item) for item in value]


def _label(value):
    if type(value) is not str or len(value) > 64 or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError('labels must be strings of at most 64 printable characters')
    return value


def _amplification(options, count):
    value = options.get('amplification', 'auto')
    if value == 'auto':
        return value
    if type(value) is list:
        return _per_channel(options, 'amplification', count, lambda v: _number(v, 'amplification', 0.1, 100))
    return [_number(value, 'amplification', 0.1, 100)] * count


def validate(options=None, channel_count=1, has_master=True):
    """Return normalized options for a job with channel_count channel WAVs; raise ValueError."""
    options = {} if options is None else options
    if type(options) is not dict:
        raise ValueError('options must be an object')
    unknown = sorted(set(options) - OPTION_KEYS)
    if unknown:
        raise ValueError(f'unknown option(s): {", ".join(unknown)}')
    name = options.get('name', 'video')
    if type(name) is not str or media.JOB_ID.fullmatch(name) is None:
        raise ValueError('name must be 1..48 chars of a-z, 0-9 and "-", starting with a letter or digit')
    channels = options.get('channels')
    if channels is None:
        channels = list(range(channel_count))
    elif (type(channels) is not list or not channels or len(set(channels)) != len(channels)
          or any(type(i) is not int or not 0 <= i < channel_count for i in channels)):
        raise ValueError(f'channels must be a nonempty list of unique indices 0..{channel_count - 1}')
    count = len(channels)
    palette = options.get('palette', 'nes')
    if palette not in PALETTES:
        raise ValueError(f'palette must be one of {", ".join(PALETTES)}')
    colors = (_per_channel(options, 'colors', count, lambda c: _color(c, 'colors')) if 'colors' in options
              else [PALETTES[palette][i % len(PALETTES[palette])] for i in range(count)])
    labels = _per_channel(options, 'labels', count, _label) if 'labels' in options else None
    begin = _number(options.get('begin_time', 0), 'begin_time', 0)
    end = options.get('end_time')
    if end is not None and _number(end, 'end_time') <= begin:
        raise ValueError('end_time must be greater than begin_time')
    master = options.get('include_master_audio', has_master)
    if type(master) is not bool:
        raise ValueError('include_master_audio must be a boolean')
    if master and not has_master:
        raise ValueError('include_master_audio requires wav/master.wav in the job')
    return {
        'name': name,
        'width': _int(options, 'width', 320, 3840, 1280),
        'height': _int(options, 'height', 240, 2160, 720),
        'fps': _fps(options.get('fps', 60)),
        'layout': _layout(options.get('layout'), count),
        'line_width': _number(options.get('line_width', 1.5), 'line_width', 0.5, 6),
        'background': _background(options.get('background', '#10131c')),
        'grid_color': _color(options.get('grid_color', '#24304a'), 'grid_color'),
        'midline_color': _color(options.get('midline_color', '#3a4560'), 'midline_color'),
        'channels': channels, 'colors': colors, 'labels': labels,
        'begin_time': begin, 'end_time': end,
        'label_size': _int(options, 'label_size', 8, 72, 20),
        'include_master_audio': master,
        'amplification': _amplification(options, count),
    }


def _fps(value):
    if type(value) is not int or value not in (30, 60):
        raise ValueError('fps must be 30 or 60')
    return value


# YAML and background ------------------------------------------------------

def _q(text):
    """Double-quoted YAML scalar; JSON string escapes are a valid subset of YAML's."""
    return json.dumps(text, ensure_ascii=True)


def build_yaml(opts, wav_paths, labels, master_path, bg_image, gains):
    """corrscope 0.8.1 config text; paths are relative to the config folder (also the cwd)."""
    layout = opts['layout']
    count_key = 'ncols' if 'ncols' in layout else 'nrows'
    background = opts['background'] if type(opts['background']) is str else '#000000'
    out = ['!Config',
           f'master_audio: {_q(master_path) if master_path else ""}'.rstrip(),
           f'begin_time: {opts["begin_time"]}',
           f'end_time: {"" if opts["end_time"] is None else opts["end_time"]}'.rstrip(),
           f'fps: {opts["fps"]}',
           'trigger_ms: 40', 'render_ms: 40', 'trigger_subsampling: 1', 'render_subsampling: 2',
           'render_subfps: 2', 'amplification: 1',
           'trigger_stereo: !Flatten SumAvg', 'render_stereo: !Flatten SumAvg',
           'trigger: !CorrelationTriggerConfig', '  edge_direction: 1', '  post_trigger:',
           '  post_radius: 3', '  mean_responsiveness: 0.0', '  edge_strength: 1.0',
           '  slope_width: 0.25', '  responsiveness: 0.5', '  buffer_falloff: 0.5',
           '  reset_below: 0.3', '  pitch_tracking: !SpectrumConfig {}', 'channels:']
    for path, label, color, gain in zip(wav_paths, labels, opts['colors'], gains):
        out += ['- !ChannelConfig', f'  wav_path: {_q(path)}', f'  label: {_q(label)}',
                f'  line_color: {_q(color)}', f'  amplification: {float(gain)}']
    out += ['layout: !LayoutConfig', f'  orientation: {layout["orientation"]}',
            f'  {count_key}: {layout[count_key]}', '  stereo_orientation: h',
            'render: !RendererConfig', f'  width: {opts["width"]}', f'  height: {opts["height"]}',
            f'  line_width: {float(opts["line_width"])}', '  line_outline_width: 0.0',
            '  grid_line_width: 1.0', f'  bg_color: {_q(background)}', f'  bg_image: {_q(bg_image)}',
            '  init_line_color: "#ffffff"', '  global_line_outline_color: "#000000"',
            '  global_color_by_pitch: false', '  pitch_colors:']
    out += [f'  - {_q(c)}' for c in PITCH_COLORS]
    out += [f'  grid_color: {_q(opts["grid_color"])}', '  stereo_grid_opacity: 0.25',
            f'  midline_color: {_q(opts["midline_color"])}', '  v_midline: true', '  h_midline: true',
            '  label_font: !Font', '    family:', '    bold: false', '    italic: false',
            f'    size: {opts["label_size"]}', '    toString:',
            '  label_position: !LabelPosition LeftTop', '  label_padding_ratio: 0.5',
            '  label_color_override:', '  antialiasing: true', '  res_divisor: 1.3333333333333333']
    return '\n'.join(out) + '\n'


def _rgb(color):
    return bytes(int(color[i:i + 2], 16) for i in (1, 3, 5))


def gradient_png(path, width, height, stops, direction):
    """Write an 8-bit RGB PNG blending stops[0] -> stops[1] top-down or left-right."""
    a, b = _rgb(stops[0]), _rgb(stops[1])
    steps = height if direction == 'vertical' else width

    def mix(i):
        t = i / (steps - 1) if steps > 1 else 0
        return bytes(round(x + (y - x) * t) for x, y in zip(a, b))

    if direction == 'vertical':
        raw = b''.join(b'\x00' + mix(i) * width for i in range(height))
    else:
        raw = (b'\x00' + b''.join(mix(i) for i in range(width))) * height

    def chunk(kind, body):
        return struct.pack('>I', len(body)) + kind + body + struct.pack('>I', zlib.crc32(kind + body))

    Path(path).write_bytes(b'\x89PNG\r\n\x1a\n'
                           + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
                           + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))


def _asset(job, name):
    assets = media.job_dir(job) / 'assets'
    if assets.is_symlink():
        raise ValueError('job assets folder must not be a symlink')
    path = assets / name
    if path.is_symlink():
        raise ValueError('background image must not be a symlink')
    if not path.exists():
        raise FileNotFoundError(f'background image {name!r} not found in {job}/assets/')
    if not path.is_file() or path.resolve().parent != assets.resolve():
        raise ValueError('background image must be a regular file inside the job assets folder')
    return path


# runner -------------------------------------------------------------------

def corrscope_command():
    """argv prefix for corrscope; DNFT_CORRSCOPE_CMD (JSON list) replaces wine + the bundled exe."""
    override = os.environ.get('DNFT_CORRSCOPE_CMD')
    if override is None:
        return ['wine', str(BUNDLE / 'corrscope.exe')]
    try:
        argv = json.loads(override)
    except ValueError:
        argv = None
    if type(argv) is not list or not argv or any(type(a) is not str for a in argv):
        raise ValueError('DNFT_CORRSCOPE_CMD must be a nonempty JSON list of strings')
    return argv


def corrscope_env(base=None):
    """Environment for corrscope under Wine: dedicated prefix and bundled ffmpeg on WINEPATH."""
    env = dict(os.environ if base is None else base)
    env.update(WINEPREFIX=str(WINE_PREFIX), WINEARCH='win64', WINEDEBUG='-all',
               WINEPATH='Z:' + str(FFMPEG_BIN).replace('/', '\\'))
    return env


def auto_gain(path, begin, end):
    """Gain that makes a channel's loud passages fill its cell; 1.0 when silent or unreadable."""
    import numpy as np
    from dnft_audio_analysis import read_wav
    try:
        _, peak, rate, _ = read_wav(path)
    except ValueError:
        return 1.0
    peak = peak[int(begin * rate):None if end is None else int(end * rate)]
    size = max(1, rate // 60)  # One video frame.
    peak = peak[:len(peak) - len(peak) % size].reshape(-1, size).max(axis=1)
    if not len(peak) or peak.max() <= 0:
        return 1.0
    # Only sounding frames count, and rare spikes may touch the cell edge.
    level = float(np.percentile(peak[peak >= peak.max() * 0.05], 98))
    return round(min(MAX_AUTO_GAIN, AUTO_LEVEL / level), 2)


def _relative(path):
    return Path(path).relative_to(media.root()).as_posix()


def start(job, options=None):
    """Validate, write <job>/video/<name>.yaml (+ background) and start the render task."""
    inventory = media.wav_inventory(job)
    channels = inventory['channels']
    opts = validate(options, len(channels), inventory['master'] is not None)
    if media.task_status(job, KIND)['status'] == 'running':
        raise RuntimeError(f'{KIND} task already running for job {job!r}')
    argv = corrscope_command()
    if 'DNFT_CORRSCOPE_CMD' not in os.environ:
        if shutil.which('wine') is None:
            raise FileNotFoundError('wine is required to run the bundled corrscope')
        if not (BUNDLE / 'corrscope.exe').is_file():
            raise FileNotFoundError(f'corrscope bundle not found at {BUNDLE}')
    background = opts['background']
    image = _asset(job, background['image']) if type(background) is dict and 'image' in background else None
    video = media.job_dir(job) / 'video'
    video.mkdir(exist_ok=True)
    name = opts['name']
    bg_image = ''
    if image is not None:
        bg_image = f'../assets/{image.name}'
    elif type(background) is dict:
        gradient_png(video / f'{name}-bg.png', opts['width'], opts['height'],
                     background['gradient'], background['direction'])
        bg_image = f'{name}-bg.png'
    selected = [channels[i] for i in opts['channels']]
    labels = opts['labels'] or [media.channel_label(p) for p in selected]
    gains = opts['amplification']
    if gains == 'auto':
        gains = [auto_gain(p, opts['begin_time'], opts['end_time']) for p in selected]
    config = video / f'{name}.yaml'
    config.write_text(build_yaml(opts, [f'../wav/{p.name}' for p in selected], labels,
                                 '../wav/master.wav' if opts['include_master_audio'] else None,
                                 bg_image, gains), encoding='utf-8')
    output = video / f'{name}.mp4'
    if output.exists():
        output.unlink()
    state = media.start_task(job, KIND, [*argv, config.name, '-r', output.name],
                             env=corrscope_env(), cwd=video, outputs=[output])
    return {'job': job, 'video': name, 'status': state['status'],
            'config': _relative(config), 'output': _relative(output), 'channels': labels,
            'amplification': gains}


def status(job):
    """Task state; adds the video path and size when done, exit code + log tail on failure."""
    state = media.task_status(job, KIND)
    result = {k: state[k] for k in ('job', 'status', 'started', 'finished', 'exit_code', 'error')
              if k in state}
    result['kind'] = KIND
    outputs = state.get('outputs') or []
    if state['status'] == 'done' and outputs:
        output = Path(outputs[0])
        if output.is_file():
            result['video'] = {'path': _relative(output), 'bytes': output.stat().st_size}
        else:
            result.update(status='failed', error='corrscope exited 0 but produced no video')
    if result['status'] == 'failed':
        result['log_tail'] = state.get('log_tail', '')
    return result
