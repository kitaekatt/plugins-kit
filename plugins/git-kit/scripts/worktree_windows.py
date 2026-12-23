"""Windows directory use: which processes hold a folder, a file below it, or run code from it.

NTFS refuses to rename a folder while any handle is open below it, whatever
the handle's share mode and whoever owns it. ``tree_in_use`` asks for a rename
onto the folder's own parent, without replacement. That name always exists, so
the request always fails and nothing moves; the failure tells the two cases
apart. The cost is under a millisecond for a whole tree.

``holders`` then descends only into folders that are in use, and asks NTFS for
the pids of each folder and file there. That query costs tens of milliseconds,
so it never walks an unused tree.

A running image or a loaded module keeps no handle, so ``modules`` reads the
module lists. A process that this user cannot open (another user's or an
elevated one) is skipped there. Its open handles still count, and Windows
refuses to delete a mapped image.
"""

from __future__ import annotations

import ctypes
import functools
import os
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

_READ_ATTRIBUTES, _DELETE, _SYNCHRONIZE = 0x80, 0x10000, 0x100000
_SHARE_ALL, _OPEN_EXISTING = 7, 3
_BACKUP_SEMANTICS, _OPEN_REPARSE_POINT = 0x02000000, 0x00200000
_QUERY_INFORMATION, _QUERY_LIMITED_INFORMATION, _VM_READ = 0x400, 0x1000, 0x10
_LIST_MODULES_ALL = 3
_RENAME_INFORMATION, _PROCESS_IDS_USING_FILE = 10, 47
_STATUS_ACCESS_DENIED, _STATUS_NAME_COLLISION, _STATUS_LENGTH_MISMATCH = 0xC0000022, 0xC0000035, 0xC0000004
_ERROR_NOT_FOUND, _ERROR_SHARING_VIOLATION = (2, 3), 32
SEARCH_SECONDS = 30


@functools.cache
def _dlls() -> tuple[Any, Any]:
    from ctypes import wintypes as w

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    kernel.CreateFileW.restype = w.HANDLE
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.K32EnumProcessModulesEx.argtypes = [w.HANDLE, w.LPVOID, w.DWORD, w.LPDWORD, w.DWORD]
    kernel.K32GetModuleFileNameExW.argtypes = [w.HANDLE, w.HMODULE, w.LPWSTR, w.DWORD]
    kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, w.LPDWORD]
    native = ctypes.WinDLL("ntdll")
    for function in (native.NtSetInformationFile, native.NtQueryInformationFile):
        function.argtypes = [w.HANDLE, w.LPVOID, w.LPVOID, w.ULONG, ctypes.c_int]
        function.restype = ctypes.c_uint32
    return kernel, native


def _open(path: str, access: int) -> int:
    """A handle to the path itself (a link is not followed) that lets every other open succeed."""
    handle = _dlls()[0].CreateFileW(_extended(path), access, _SHARE_ALL, None, _OPEN_EXISTING,
                                    _BACKUP_SEMANTICS | _OPEN_REPARSE_POINT, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle


def _extended(path: str) -> str:
    if path.startswith("\\\\?\\"):
        return path
    return "\\\\?\\UNC\\" + path[2:] if path.startswith("\\\\") else "\\\\?\\" + path


def tree_in_use(path: str) -> bool:
    """True when a process holds the folder or anything below it; an absent folder is unused."""
    kernel, native = _dlls()
    try:
        handle = _open(path, _DELETE | _SYNCHRONIZE | _READ_ATTRIBUTES)
    except OSError as exc:
        if exc.winerror in _ERROR_NOT_FOUND:
            return False
        if exc.winerror == _ERROR_SHARING_VIOLATION:
            return True  # Held without FILE_SHARE_DELETE, as a working directory is.
        raise
    try:
        # FILE_RENAME_INFORMATION: ReplaceIfExists (0) and padding, RootDirectory, name length, name.
        target = ("\\??\\" + _extended(os.path.dirname(path))[4:]).encode("utf-16-le")
        data = bytes(16) + len(target).to_bytes(4, "little") + target + bytes(2)
        status = native.NtSetInformationFile(handle, (ctypes.c_void_p * 2)(), data, len(data), _RENAME_INFORMATION)
    finally:
        kernel.CloseHandle(handle)
    if status == _STATUS_NAME_COLLISION:
        return False
    if status == _STATUS_ACCESS_DENIED:
        return True
    raise OSError(f"Cannot check use of {path}: unexpected NTSTATUS {status:#x}")


def _pids(path: str) -> list[int]:
    """Processes with an open handle to this one file or folder."""
    kernel, native = _dlls()
    try:
        handle = _open(path, _READ_ATTRIBUTES)
    except OSError as exc:
        if exc.winerror in _ERROR_NOT_FOUND:
            return []  # Deleted after the listing.
        raise
    try:
        size = 4096
        while True:
            # FILE_PROCESS_IDS_USING_FILE_INFORMATION: a count, padding, then pointer-sized pids.
            buffer = ctypes.create_string_buffer(size)
            status = native.NtQueryInformationFile(handle, (ctypes.c_void_p * 2)(), buffer, size,
                                                   _PROCESS_IDS_USING_FILE)
            if status != _STATUS_LENGTH_MISMATCH:
                break
            size *= 2
    finally:
        kernel.CloseHandle(handle)
    if status:
        raise OSError(f"Cannot list the processes using {path}: NTSTATUS {status:#x}")
    width = ctypes.sizeof(ctypes.c_void_p)
    count = int.from_bytes(buffer.raw[:4], "little")
    return [int.from_bytes(buffer.raw[width * i:width * (i + 1)], "little") for i in range(1, count + 1)]


def holders(root: str) -> dict[int, str]:
    """pid -> one path that it holds at or below ``root``. Use that has no process is an error."""
    deadline = time.monotonic() + SEARCH_SECONDS
    while tree_in_use(root):
        found: dict[int, str] = {}
        pending = [root]
        while pending:
            folder = pending.pop()
            entries = [folder]
            try:
                with os.scandir(_extended(folder)) as listing:
                    for entry in listing:
                        child = os.path.join(folder, entry.name)
                        if entry.is_dir(follow_symlinks=False) and not entry.is_junction():
                            if tree_in_use(child):
                                pending.append(child)
                        else:
                            entries.append(child)
            except FileNotFoundError:
                continue  # Deleted after the listing.
            for path in entries:
                if time.monotonic() > deadline:
                    raise TimeoutError(f"{root} is in use, but the search for the process took over {SEARCH_SECONDS} s")
                for pid in _pids(path):
                    found.setdefault(pid, path)
        if found:
            return found
        if time.monotonic() > deadline:
            raise TimeoutError(f"{root} is in use, but no process claims it")
        time.sleep(0.05)  # The use ended during the search; ask again.
    return {}


def modules(pids: Iterable[int]) -> dict[int, list[str]]:
    """Paths of the running image and the loaded modules of each process that this user can open."""
    from ctypes import wintypes as w

    kernel, _ = _dlls()
    result: dict[int, list[str]] = {}
    for pid in pids:
        name = ctypes.create_unicode_buffer(32768)
        paths = []
        handle = kernel.OpenProcess(_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            continue  # Exited, or a protected system process.
        try:
            if kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(w.DWORD(len(name)))):
                paths.append(name.value)
        finally:
            kernel.CloseHandle(handle)
        handle = kernel.OpenProcess(_QUERY_INFORMATION | _VM_READ, False, pid)
        if handle:
            try:
                needed, capacity = w.DWORD(), 1024
                while True:
                    loaded = (w.HMODULE * capacity)()
                    listed = kernel.K32EnumProcessModulesEx(handle, loaded, ctypes.sizeof(loaded),
                                                            ctypes.byref(needed), _LIST_MODULES_ALL)
                    count = needed.value // ctypes.sizeof(w.HMODULE)
                    if not listed or count <= capacity:
                        break
                    capacity = count + 64
                for module in loaded[:count] if listed else []:  # Not listed: starting or exiting.
                    if kernel.K32GetModuleFileNameExW(handle, module, name, len(name)):
                        paths.append(name.value)
            finally:
                kernel.CloseHandle(handle)
        result[pid] = paths
    return result


def below(root: str, path: str) -> bool:
    """Windows path text comparison: case and slash style do not count."""
    root, path = (os.path.normcase(text).removeprefix("\\\\?\\").rstrip("\\") for text in (root, path))
    return path == root or path.startswith(root + "\\")


def users(path: Path, pids: set[int]) -> dict[int, str]:
    """pid -> what it uses at or below ``path``, among ``pids`` for modules and among all processes for handles."""
    root = os.path.realpath(path)
    found = holders(root)
    for pid, paths in modules(pids - set(found)).items():
        used = next((item for item in paths if below(root, item)), None)
        if used:
            found[pid] = used
    return found
