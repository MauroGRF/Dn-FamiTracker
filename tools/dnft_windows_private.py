"""Windows storage for the bridge key: one folder that only the current user can open.

The access list is written when the folder is created and checked on every read,
together with the owner. Administrators and the system keep access, as they do for
any file; nothing here protects against them.
"""
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import stat

DATA = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData/Local') / 'Dn-FamiTracker-Agent'
SYSTEM, ADMINISTRATORS = 'S-1-5-18', 'S-1-5-32-544'
OWNER_AND_DACL = 1 | 4
ALLOW, DENY = 0, 1
INHERIT_ONLY = 8

_advapi = ctypes.WinDLL('advapi32', use_last_error=True)
_kernel = ctypes.WinDLL('kernel32', use_last_error=True)
_pointer, _dword = ctypes.c_void_p, wintypes.DWORD
_kernel.GetCurrentProcess.restype = wintypes.HANDLE
_kernel.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel.LocalFree.argtypes = [_pointer]
_kernel.CreateDirectoryW.argtypes = [wintypes.LPCWSTR, _pointer]
_advapi.OpenProcessToken.argtypes = [wintypes.HANDLE, _dword, ctypes.POINTER(wintypes.HANDLE)]
_advapi.GetTokenInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, _pointer, _dword, ctypes.POINTER(_dword)]
_advapi.ConvertSidToStringSidW.argtypes = [_pointer, ctypes.POINTER(_pointer)]
_advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
    wintypes.LPCWSTR, _dword, ctypes.POINTER(_pointer), _pointer]
_advapi.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, _dword, ctypes.POINTER(_pointer),
                                          _pointer, ctypes.POINTER(_pointer), _pointer, ctypes.POINTER(_pointer)]
_advapi.GetNamedSecurityInfoW.restype = _dword
_advapi.GetAce.argtypes = [_pointer, _dword, ctypes.POINTER(_pointer)]


class _Attributes(ctypes.Structure):
    _fields_ = [('length', _dword), ('descriptor', _pointer), ('inherit', wintypes.BOOL)]


def _check(result):
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())


def _sid_text(sid):
    text = _pointer()
    _check(_advapi.ConvertSidToStringSidW(sid, ctypes.byref(text)))
    try:
        return ctypes.wstring_at(text.value)
    finally:
        _kernel.LocalFree(text)


def current_user():
    token = wintypes.HANDLE()
    _check(_advapi.OpenProcessToken(_kernel.GetCurrentProcess(), 8, ctypes.byref(token)))  # TOKEN_QUERY
    try:
        size = _dword()
        _advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))  # TokenUser
        data = ctypes.create_string_buffer(size.value)
        _check(_advapi.GetTokenInformation(token, 1, data, size, ctypes.byref(size)))
        return _sid_text(_pointer.from_buffer(data).value)
    finally:
        _kernel.CloseHandle(token)


def access(path):
    """Owner and the accounts that the access list lets in; None when anyone may enter."""
    owner, dacl, descriptor = _pointer(), _pointer(), _pointer()
    code = _advapi.GetNamedSecurityInfoW(str(path), 1, OWNER_AND_DACL, ctypes.byref(owner), None,
                                         ctypes.byref(dacl), None, ctypes.byref(descriptor))
    if code:
        raise ctypes.WinError(code)
    try:
        if not dacl.value:
            return _sid_text(owner), None
        allowed = set()
        for index in range(ctypes.c_ushort.from_address(dacl.value + 4).value):
            entry = _pointer()
            _check(_advapi.GetAce(dacl, index, ctypes.byref(entry)))
            kind = ctypes.c_ubyte.from_address(entry.value).value
            flags = ctypes.c_ubyte.from_address(entry.value + 1).value
            if kind == DENY or flags & INHERIT_ONLY:
                continue
            if kind != ALLOW:
                raise PermissionError('unsupported access entry')
            allowed.add(_sid_text(entry.value + 8))
        return _sid_text(owner), allowed
    finally:
        _kernel.LocalFree(descriptor)


def check(path, directory):
    """Reject links, other kinds of file, and anything another account owns or can open."""
    info = os.lstat(path)
    if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or stat.S_ISDIR(info.st_mode) != directory:
        raise PermissionError('unexpected kind of file')
    trusted = {current_user(), SYSTEM, ADMINISTRATORS}
    owner, allowed = access(path)
    if owner not in trusted or allowed is None or not allowed <= trusted:
        raise PermissionError('other accounts have access')


def create_directory(path):
    """Create the private folder; what is created inside inherits its access list."""
    rights = ''.join(f'(A;OICI;FA;;;{sid})' for sid in (SYSTEM, ADMINISTRATORS, current_user()))
    descriptor = _pointer()
    _check(_advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        'D:P' + rights, 1, ctypes.byref(descriptor), None))
    try:
        attributes = _Attributes(ctypes.sizeof(_Attributes), descriptor, False)
        if not _kernel.CreateDirectoryW(str(path), ctypes.byref(attributes)):
            error = ctypes.get_last_error()
            if error != 183:  # ERROR_ALREADY_EXISTS: check() decides whether it can be used.
                raise ctypes.WinError(error)
    finally:
        _kernel.LocalFree(descriptor)
