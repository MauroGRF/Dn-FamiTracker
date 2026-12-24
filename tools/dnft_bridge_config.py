"""Private bridge credentials; never replace an existing configuration."""
import json
import os
from pathlib import Path
import re
import socket
import stat

DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / '.dnft-private/bridge.json'
SETUP_ERROR = 'Private bridge configuration unavailable or unsafe. Run PROBAR-MCP.sh; check private file ownership and permissions.'
if os.name == 'nt':
    import dnft_windows_private as windows
    DEFAULT_CONFIG = windows.DATA / 'bridge.json'
    SETUP_ERROR = 'Private bridge configuration unavailable or unsafe. Run setup.bat again.'


class ConfigError(Exception):
    def __init__(self):
        super().__init__(SETUP_ERROR)


def _private(info, mode):
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != mode:
        raise ConfigError()


def _pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ConfigError()
        result[key] = value
    return result


def _read(directory, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        _private(info, 0o600)
        if not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
            raise ConfigError()
        raw = stream.read(4097)
    return _parse(raw)


def _parse(raw):
    if len(raw) > 4096:
        raise ConfigError()
    data = json.loads(raw, object_pairs_hook=_pairs)
    if (type(data) is not dict or set(data) != {'port', 'token'}
            or type(data['port']) is not int or not 1024 <= data['port'] <= 65535
            or type(data['token']) is not str or not re.fullmatch('[0-9a-f]{32,128}', data['token'])):
        raise ConfigError()
    return data


def _new_credentials():
    with socket.socket() as reserve:
        reserve.bind(('127.0.0.1', 0))
        return {'port': reserve.getsockname()[1], 'token': os.urandom(32).hex()}


def _load_windows(path, create):
    temporary = None
    try:
        path = Path(os.path.abspath(path))
        if create:
            windows.create_directory(path.parent)
        windows.check(path.parent, directory=True)
        if create and not path.exists():
            temporary = path.with_name('.bridge-' + os.urandom(16).hex())
            with open(temporary, 'x') as stream:
                json.dump(_new_credentials(), stream)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.rename(temporary, path)  # Fails on Windows when the name is taken.
                temporary = None
            except FileExistsError:
                pass  # Another setup won; use its credentials.
        windows.check(path, directory=False)
        with open(path, 'rb') as stream:
            return _parse(stream.read(4097))
    except (OSError, ValueError, TypeError, RecursionError):
        raise ConfigError() from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def load_config(path=DEFAULT_CONFIG, *, create=False):
    """Read, or exclusively publish fully written credentials; errors never echo data.

    Walk directories with no-follow dirfds. Only the final private directory may
    be created, and only it must have mode 0700 and belong to the current uid.
    """
    if os.name == 'nt':
        return _load_windows(path, create)
    directory = None
    temporary = None
    try:
        path = Path(os.path.abspath(path))  # Do not resolve away symlinks.
        directory = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
        for index, part in enumerate(path.parts[1:-1]):
            last = index == len(path.parts) - 3
            if last and create:
                try:
                    os.mkdir(part, 0o700, dir_fd=directory)
                except FileExistsError:
                    pass
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        _private(os.fstat(directory), 0o700)
        try:
            return _read(directory, path.name)
        except FileNotFoundError:
            if not create:
                raise
        data = _new_credentials()
        candidate = '.bridge-' + os.urandom(16).hex()
        fd = os.open(candidate, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                     0o600, dir_fd=directory)
        temporary = candidate
        with os.fdopen(fd, 'w') as stream:
            json.dump(data, stream)
            stream.flush()
            os.fsync(stream.fileno())
        try:
            os.link(temporary, path.name, src_dir_fd=directory, dst_dir_fd=directory,
                    follow_symlinks=False)
            os.fsync(directory)
        except FileExistsError:
            pass  # Another launcher won; validate/reuse its credentials.
        return _read(directory, path.name)
    except (OSError, ValueError, TypeError, RecursionError):
        raise ConfigError() from None
    finally:
        if directory is not None:
            try:
                if temporary is not None:
                    os.unlink(temporary, dir_fd=directory)
            finally:
                os.close(directory)


def bridge_environment(config, inherited):
    """One shared credential-to-environment mapping for launcher and adapter."""
    return dict(inherited, DNFT_BRIDGE_PORT=str(config['port']), DNFT_BRIDGE_TOKEN=config['token'])
