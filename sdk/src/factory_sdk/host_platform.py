"""Which host operating systems the CLI supports.

Violation prevented: Silent Fallback. On native Windows `factory init` would write C:\\ paths
that compose cannot mount, and the stack then fails later with an error that never mentions
the real cause. Refusing up front with the supported route is the only honest outcome.
The same holds for a WSL2 clone on a Windows drive (/mnt/c): bind mounts, 0600 secret-file modes,
chown and file watching misbehave there, and the failure surfaces later without naming the mount.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

NATIVE_WINDOWS_REFUSAL = (
    "Native Windows is not supported. Run Software Factory inside WSL2: install a Linux "
    "distribution, clone the repository on the Linux filesystem (for example ~/software-factory, "
    "not /mnt/c), enable Docker Desktop's WSL2 backend, and run `factory` from that shell. "
    "See docs/getting-started.md, section 'Windows (WSL2)'."
)


def native_windows_refusal(platform: str | None = None) -> str | None:
    """The reason to stop, or None on a supported host. `platform` is a seam for tests."""
    current = sys.platform if platform is None else platform
    return NATIVE_WINDOWS_REFUSAL if current == "win32" else None


MOUNTED_WINDOWS_DRIVE_REFUSAL = (
    "{path} is on a Windows drive mounted into WSL2 (a {fstype} filesystem), where bind mounts, "
    "0600 secret-file permissions, chown and file watching do not behave. Clone the repository on "
    "the Linux filesystem (for example ~/software-factory) and run `factory` from there."
)
# A WSL2 kernel can have drvfs mounts, so an unreadable mount table is not evidence that the path is safe.
MOUNTINFO_UNREADABLE_REFUSAL = (
    "Cannot tell whether {path} is on a Windows drive: /proc/self/mountinfo is empty or unreadable on this WSL2 kernel. "
    "Run `factory` from a clone on the Linux filesystem (for example ~/software-factory)."
)
# The filesystem type, not the path text, is what breaks: a custom [automount] root or a symlinked
# checkout still lands on one of these, while /mnt/c on a non-WSL host does not.
_WINDOWS_DRIVE_FILESYSTEMS = frozenset({"drvfs", "9p"})
_MOUNTINFO = Path("/proc/self/mountinfo")


def windows_drive_mount_refusal(path: Path, kernel_banner: str | None = None, mountinfo: str | None = None) -> str | None:
    """The reason to stop when `path` is on a Windows drive under WSL2, else None. `kernel_banner` and `mountinfo` are seams for tests."""
    banner = _read_text(Path("/proc/version")) if kernel_banner is None else kernel_banner
    if "microsoft" not in banner.lower():
        return None
    mounts = _read_text(_MOUNTINFO) if mountinfo is None else mountinfo
    if not mounts.strip():
        return MOUNTINFO_UNREADABLE_REFUSAL.format(path=path)
    fstype = _filesystem_type(path.resolve().as_posix(), mounts)
    if fstype not in _WINDOWS_DRIVE_FILESYSTEMS:
        return None
    return MOUNTED_WINDOWS_DRIVE_REFUSAL.format(path=path, fstype=fstype)


def _filesystem_type(resolved_path: str, mountinfo: str) -> str | None:
    """The type of the mount with the longest mount point that contains the path (later mounts shadow earlier ones)."""
    best_point, best_type = "", None
    for point, fstype in _mounts(mountinfo):
        covers = resolved_path == point or resolved_path.startswith(point.rstrip("/") + "/")
        if covers and len(point) >= len(best_point):
            best_point, best_type = point, fstype
    return best_type


def _mounts(mountinfo: str):
    for line in mountinfo.splitlines():
        head, separator, tail = line.partition(" - ")
        fields = head.split()
        if separator and len(fields) > 4 and tail.split():
            yield re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), fields[4]), tail.split()[0]


def _read_text(path: Path) -> str:
    try:
        return path.read_text()
    except OSError:
        # No /proc here means this is not a WSL2 kernel, so there is no drive mount to refuse.
        return ""
