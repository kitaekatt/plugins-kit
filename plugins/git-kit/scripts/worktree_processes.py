"""Process facts: start time as ps lstart text, parent, argv, and the process census.

macOS reads the kernel in-process (sysctl and libproc through ctypes): /bin/ps
is setuid root, and a sandbox such as Codex's Seatbelt profile refuses to run
it. Linux runs ps, which is not setuid. On Windows only ``table`` is served,
through CIM; its ``command`` is ``""`` for a process that this user cannot read.

Each fact is the one ``ps`` prints: ``start`` is ``ps -o lstart=`` text,
``executable`` is ``ps -o comm=`` (argv[0] on macOS), ``command`` is
``ps -o args=``. Holder records and Claude Code's sessions/<pid>.json store
the start text, so it must stay byte-identical to ps.

On macOS the kernel can refuse a process's argv. Then ``executable`` is the
kernel's short process name and ``command`` says why there is no argv:
``""`` for a zombie, another user's process without root (EINVAL), and a
process that was exec'ing or exiting during the read (EIO), as ps shows no
argv for them; ``None`` for a same-user process that a sandbox hides (EPERM),
which is unknown evidence.
A process that does not exist raises ProcessLookupError.
"""

from __future__ import annotations

import ctypes
import errno
import functools
import json
import os
import subprocess
import sys
import time
from typing import Any

_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def start_text(seconds: int, *, utc: bool = False) -> str:
    """ps lstart text, "%a %b %e %H:%M:%S %Y" in the C locale, local time or UTC."""
    t = time.gmtime(seconds) if utc else time.localtime(seconds)
    return (f"{_DAYS[t.tm_wday]} {_MONTHS[t.tm_mon - 1]} {t.tm_mday:2d} "
            f"{t.tm_hour:02d}:{t.tm_min:02d}:{t.tm_sec:02d} {t.tm_year}")


def start(pid: int, *, utc: bool = False) -> str:
    """The process start time as ``ps -o lstart=`` prints it (in UTC with ``utc``)."""
    if sys.platform == "darwin":
        return start_text(_kinfo(pid)[0], utc=utc)
    return _ps_field(pid, "lstart=", utc=utc)


def info(pid: int) -> dict[str, Any]:
    """Parent pid, executable (ps comm) and command line (ps args) of one process."""
    if sys.platform == "darwin":
        _, ppid, name, zombie = _kinfo(pid)
        return {"ppid": ppid, **_command(pid, name, zombie)}
    parent, executable = _ps_field(pid, "ppid=,comm=").split(None, 1)
    return {"ppid": int(parent), "executable": executable, "command": _ps_field(pid, "args=")}


def table() -> list[dict[str, Any]]:
    """Every visible process: pid, ppid, executable and command."""
    if sys.platform == "darwin":
        rows = []
        for pid in _all_pids():
            try:
                _, ppid, name, zombie = _kinfo(pid)
                rows.append({"pid": pid, "ppid": ppid, **_command(pid, name, zombie)})
            except ProcessLookupError:
                continue  # Exited after the listing.
        return rows
    if os.name == "nt":
        return _windows_table()
    names = subprocess.run(["ps", "-axo", "pid=,ppid=,comm="], capture_output=True, text=True, check=True, timeout=15)
    commands = subprocess.run(["ps", "-axo", "pid=,args="], capture_output=True, text=True, check=True, timeout=15)
    by_pid = {}
    for line in commands.stdout.splitlines():
        fields = line.strip().split(None, 1)
        if len(fields) == 2:
            by_pid[int(fields[0])] = fields[1]
    rows = []
    for line in names.stdout.splitlines():
        fields = line.strip().split(None, 2)
        if len(fields) != 3:
            raise ValueError(f"ps returned an invalid process row: {line!r}")
        pid = int(fields[0])
        rows.append({"pid": pid, "ppid": int(fields[1]), "executable": fields[2], "command": by_pid.get(pid, "")})
    return rows


def _windows_table() -> list[dict[str, Any]]:
    result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
        "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
        "@(Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name,CommandLine) | ConvertTo-Json -Compress"],
        capture_output=True, encoding="utf-8", errors="replace", check=True, timeout=30)
    rows = json.loads(result.stdout)
    if not isinstance(rows, list):
        raise ValueError("The Windows process census is not a list")
    return [{"pid": row["ProcessId"], "ppid": row["ParentProcessId"], "executable": row["Name"],
             "command": row["CommandLine"] or ""} for row in rows]


def _ps_field(pid: int, field: str, *, utc: bool = False) -> str:
    result = subprocess.run(["ps", "-p", str(pid), "-o", field], capture_output=True, text=True, check=False,
                            timeout=15, env={**os.environ, "TZ": "UTC"} if utc else None)
    if result.returncode == 1 and not result.stdout.strip() and not result.stderr.strip():
        raise ProcessLookupError(f"Process {pid} does not exist")
    if result.returncode != 0 or not result.stdout.strip():
        raise OSError(f"ps -p {pid} -o {field} failed: {result.stderr.strip() or result.returncode}")
    return result.stdout.strip()


# macOS: sysctl(3) names and the 64-bit struct kinfo_proc layout (sys/sysctl.h, sys/proc.h).
_CTL_KERN, _KERN_ARGMAX, _KERN_PROC, _KERN_PROC_PID, _KERN_PROCARGS2 = 1, 8, 14, 1, 49
_KINFO_SIZE = 648
_P_STARTTIME_SEC = 0    # kp_proc.p_un.__p_starttime.tv_sec, int64
_P_STAT, _SZOMB = 36, 5  # kp_proc.p_stat, char; a zombie
_P_COMM = slice(243, 260)  # kp_proc.p_comm[MAXCOMLEN + 1]
_E_PPID = 560           # kp_eproc.e_ppid, int32


@functools.cache
def _libc() -> ctypes.CDLL:
    libc = ctypes.CDLL(None, use_errno=True)
    libc.sysctl.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_uint, ctypes.c_void_p,
                            ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p, ctypes.c_size_t]
    libc.sysctl.restype = ctypes.c_int
    libc.proc_listallpids.argtypes = [ctypes.c_void_p, ctypes.c_int]
    libc.proc_listallpids.restype = ctypes.c_int
    return libc


def _sysctl(name: list[int], size: int) -> bytes:
    mib = (ctypes.c_int * len(name))(*name)
    buffer = ctypes.create_string_buffer(size)
    length = ctypes.c_size_t(size)
    if _libc().sysctl(mib, len(name), buffer, ctypes.byref(length), None, 0) != 0:
        error = ctypes.get_errno()
        raise OSError(error, f"sysctl {name}: {os.strerror(error)}")
    return buffer.raw[:length.value]


def _kinfo(pid: int) -> tuple[int, int, str, bool]:
    """(start seconds, ppid, short name, zombie) from the kinfo_proc that ps itself reads."""
    raw = _sysctl([_CTL_KERN, _KERN_PROC, _KERN_PROC_PID, pid], _KINFO_SIZE)
    if not raw:
        raise ProcessLookupError(f"Process {pid} does not exist")
    if len(raw) != _KINFO_SIZE:
        raise OSError(f"kinfo_proc for pid {pid} has {len(raw)} bytes, expected {_KINFO_SIZE}")
    seconds = int.from_bytes(raw[_P_STARTTIME_SEC:_P_STARTTIME_SEC + 8], sys.byteorder, signed=True)
    ppid = int.from_bytes(raw[_E_PPID:_E_PPID + 4], sys.byteorder, signed=True)
    name = raw[_P_COMM].split(b"\0", 1)[0].decode("utf-8", errors="replace")
    return seconds, ppid, name, raw[_P_STAT] == _SZOMB


@functools.cache
def _argmax() -> int:
    return int.from_bytes(_sysctl([_CTL_KERN, _KERN_ARGMAX], 4), sys.byteorder)


def _command(pid: int, name: str, zombie: bool) -> dict[str, str | None]:
    """ps comm (argv[0]) and ps args (argv joined by spaces) from KERN_PROCARGS2."""
    if zombie:  # No argv remains; ps shows "<defunct>". A sandbox refuses the read (EPERM).
        return {"executable": name, "command": ""}
    try:
        raw = _sysctl([_CTL_KERN, _KERN_PROCARGS2, pid], _argmax())
    except OSError as exc:
        # EINVAL: another user's process without root. EIO: the process was
        # exec'ing or exiting during the read. ps prints "(name)" for both.
        if exc.errno in (errno.EINVAL, errno.EIO):
            return {"executable": name, "command": ""}
        if exc.errno == errno.EPERM:  # A sandbox hides this process from the caller.
            return {"executable": name, "command": None}
        raise
    # Layout: int argc, exec path, NUL padding, argv[0..argc-1] each NUL-terminated, then the environment.
    argc = int.from_bytes(raw[:4], sys.byteorder)
    rest = raw[4:]
    rest = rest[rest.find(b"\0"):].lstrip(b"\0")
    argv = [item.decode("utf-8", errors="replace") for item in rest.split(b"\0")[:argc]]
    return {"executable": argv[0] if argv else name, "command": " ".join(argv).strip()}


def _all_pids() -> list[int]:
    """Every pid through libproc; the sysctl KERN_PROC_ALL census is refused in the Codex sandbox."""
    libc = _libc()
    capacity = libc.proc_listallpids(None, 0) + 256
    while True:
        buffer = (ctypes.c_int * capacity)()
        count = libc.proc_listallpids(buffer, ctypes.sizeof(buffer))
        if count < 0:
            error = ctypes.get_errno()
            raise OSError(error, f"proc_listallpids: {os.strerror(error)}")
        if count < capacity:
            return [pid for pid in buffer[:count] if pid > 0]
        capacity *= 2
