"""Local project discovery, verified copies, and snapshot sessions."""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import stat
import tempfile
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from threading import Event
from typing import Callable, Iterable

CHUNK = 1024 * 1024
MAX_ENTRIES = 250_000
MAX_FILES = 10_000
APP_NAMES = ("After Effects", "Blender", "FL Studio", "Photoshop", "Premiere Pro")
EXTENSIONS = {
    ".aep": "After Effects", ".aepx": "After Effects",
    ".blend": "Blender", ".flp": "FL Studio",
    ".psd": "Photoshop", ".psb": "Photoshop", ".prproj": "Premiere Pro",
}
SKIP_DIRS = {".git", "node_modules", "__pycache__", "$recycle.bin", "system volume information"}
BACKUP_NAMES = {"backup", "backups", "autosave", "autorecover", "recovery"}


class RescueError(Exception):
    """An operation could not safely complete."""


class Cancelled(RescueError):
    pass


def check_cancel(cancel: Event | None) -> None:
    if cancel is not None and cancel.is_set():
        raise Cancelled("Operation cancelled.")


def absolute(path: Path | str) -> Path:
    return Path(os.path.abspath(os.fspath(path)))


def path_key(path: Path | str) -> str:
    return os.path.normcase(os.fspath(absolute(path)))


def is_link(st: os.stat_result) -> bool:
    return stat.S_ISLNK(st.st_mode) or bool(
        getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    )


def checked_stat(path: Path, *, directory: bool = False) -> os.stat_result:
    """Reject symbolic links, junctions and other reparse points, including ancestors."""
    path = absolute(path)
    for parent in reversed(path.parents):
        info = parent.lstat()
        if is_link(info) or not stat.S_ISDIR(info.st_mode):
            raise RescueError(f"Unsafe directory: {parent}")
    info = path.lstat()
    if is_link(info):
        raise RescueError(f"Link or reparse point skipped: {path}")
    if directory and not stat.S_ISDIR(info.st_mode):
        raise RescueError(f"Not a directory: {path}")
    if not directory and not stat.S_ISREG(info.st_mode):
        raise RescueError(f"Not a regular file: {path}")
    return info


def fingerprint(info: os.stat_result) -> tuple[int, int, int, int, int]:
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def same_file_state(left: os.stat_result, right: os.stat_result) -> bool:
    return fingerprint(left) == fingerprint(right)


def contains(parent: Path, child: Path) -> bool:
    try:
        return os.path.commonpath([path_key(parent), path_key(child)]) == path_key(parent)
    except ValueError:  # Windows paths on different drives
        return False


def classify(path: Path) -> tuple[str, str] | None:
    ext = path.suffix.lower()
    if re.fullmatch(r"\.blend[0-9]+", ext):
        return "Blender", "Save version"
    app = EXTENSIONS.get(ext)
    if app is None:
        return None
    normalized = [re.sub(r"[^a-z]", "", p.lower()) for p in path.parent.parts]
    stem = re.sub(r"[^a-z]", "", path.stem.lower())
    if any(part in BACKUP_NAMES or part.endswith(("autosave", "autorecover", "backup", "backups"))
           for part in normalized):
        kind = "Backup / autosave"
    elif "autosave" in stem or "autorecover" in stem:
        kind = "Backup / autosave"
    elif app == "Blender" and path.name.lower() == "quit.blend":
        kind = "Last session"
    else:
        kind = "Project"
    return app, kind


@dataclass(frozen=True)
class Candidate:
    path: Path
    app: str
    kind: str
    size: int
    mtime_ns: int

    @property
    def empty(self) -> bool:
        return self.size == 0


@dataclass
class ScanResult:
    files: list[Candidate] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    warning_count: int = 0
    entries: int = 0
    limited: bool = False
    cancelled: bool = False

    def warn(self, message: str) -> None:
        self.warning_count += 1
        if len(self.warnings) < 100:
            self.warnings.append(message)


def default_roots() -> list[Path]:
    """Offer existing likely locations; users choose whether to scan them."""
    home = Path.home()
    options = [Path(tempfile.gettempdir())]
    documents = [home / "Documents", home / "OneDrive" / "Documents"]
    for env in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(env):
            documents.append(Path(os.environ[env]) / "Documents")
    for docs in documents:
        for name in ("Backup", "Backups"):
            options.append(docs / "Image-Line" / "FL Studio" / "Projects" / name)
    if os.environ.get("APPDATA"):
        adobe = Path(os.environ["APPDATA"]) / "Adobe"
        try:
            for child in adobe.glob("Adobe Photoshop*"):
                options.append(child / "AutoRecover")
        except OSError:
            pass
    roots, seen = [], set()
    for path in options:
        try:
            checked_stat(path, directory=True)
        except (OSError, RescueError):
            continue
        key = path_key(path)
        if key not in seen:
            roots.append(absolute(path))
            seen.add(key)
    return roots


def scan(roots: Iterable[Path], *, excluded: Iterable[Path] = (), cancel: Event | None = None,
         progress: Callable[[str], None] | None = None, max_entries: int = MAX_ENTRIES,
         max_files: int = MAX_FILES) -> ScanResult:
    result = ScanResult()
    excluded = [absolute(p) for p in excluded]
    stack = [absolute(p) for p in roots]
    seen_dirs: set[str] = set()
    seen_files: set[str] = set()
    while stack:
        if cancel is not None and cancel.is_set():
            result.cancelled = True
            break
        directory = stack.pop()
        key = path_key(directory)
        if key in seen_dirs or any(contains(p, directory) for p in excluded):
            continue
        seen_dirs.add(key)
        try:
            checked_stat(directory, directory=True)
            with os.scandir(directory) as entries:
                for entry in entries:
                    if cancel is not None and cancel.is_set():
                        result.cancelled = True
                        break
                    if result.entries >= max_entries or len(result.files) >= max_files:
                        result.limited = True
                        break
                    result.entries += 1
                    if progress and result.entries % 500 == 0:
                        progress(f"Scanned {result.entries:,} entries · {len(result.files):,} projects")
                    path = Path(entry.path)
                    try:
                        info = entry.stat(follow_symlinks=False)
                        if is_link(info):
                            continue
                        if stat.S_ISDIR(info.st_mode):
                            if entry.name.lower() not in SKIP_DIRS:
                                stack.append(path)
                            continue
                        if not stat.S_ISREG(info.st_mode):
                            continue
                        match = classify(path)
                        file_key = path_key(path)
                        if match and file_key not in seen_files:
                            seen_files.add(file_key)
                            result.files.append(Candidate(path, *match, info.st_size, info.st_mtime_ns))
                    except (OSError, RescueError) as exc:
                        result.warn(f"{path}: {exc}")
        except (OSError, RescueError) as exc:
            result.warn(f"{directory}: {exc}")
        if result.cancelled or result.limited:
            break
    result.files.sort(key=lambda c: (-c.mtime_ns, path_key(c.path)))
    return result


def open_source(path: Path):
    before = checked_stat(path)
    handle = path.open("rb")
    try:
        if not same_file_state(before, os.fstat(handle.fileno())):
            raise RescueError("Source changed before it could be read.")
        return handle, before
    except BaseException:
        handle.close()
        raise


def verify_source(path: Path, handle, before: os.stat_result) -> None:
    if not same_file_state(before, os.fstat(handle.fileno())) or not same_file_state(before, checked_stat(path)):
        raise RescueError("Source changed during the read. Save and retry.")


def hash_file(path: Path, cancel: Event | None = None) -> str:
    path = absolute(path)
    handle, before = open_source(path)
    digest = hashlib.sha256()
    with handle:
        while True:
            check_cancel(cancel)
            chunk = handle.read(CHUNK)
            if not chunk:
                break
            digest.update(chunk)
        verify_source(path, handle, before)
    return digest.hexdigest()


@dataclass
class DuplicateResult:
    groups: dict[Path, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def find_duplicates(files: Iterable[Candidate], cancel: Event | None = None,
                    progress: Callable[[str], None] | None = None) -> DuplicateResult:
    by_size = defaultdict(list)
    for item in files:
        if item.size > 0:
            by_size[item.size].append(item)
    result = DuplicateResult()
    group_id = 0
    for candidates in by_size.values():
        if len(candidates) < 2:
            continue
        hashed = defaultdict(list)
        for item in candidates:
            check_cancel(cancel)
            if progress:
                progress(f"Checking {item.path.name}")
            try:
                before = checked_stat(item.path)
                if (before.st_size, before.st_mtime_ns) != (item.size, item.mtime_ns):
                    raise RescueError("File changed since scan; rescan first.")
                digest = hash_file(item.path, cancel)
                if not same_file_state(before, checked_stat(item.path)):
                    raise RescueError("File changed during duplicate check.")
                hashed[digest].append(item.path)
            except Cancelled:
                raise
            except (OSError, RescueError) as exc:
                result.warnings.append(f"{item.path}: {exc}")
        for paths in hashed.values():
            if len(paths) > 1:
                group_id += 1
                for path in paths:
                    result.groups[path] = group_id
    return result


@dataclass(frozen=True)
class CopyResult:
    source: Path
    output: Path | None
    digest: str
    size: int


def copy_verified(source: Path, destination: Path, *, previous_digest: str | None = None,
                  cancel: Event | None = None) -> CopyResult:
    """Create a fresh directory and a byte-verified copy; never replace user files."""
    source, destination = absolute(source), absolute(destination)
    check_cancel(cancel)
    checked_stat(destination, directory=True)
    handle, before = open_source(source)
    folder: Path | None = None
    partial: Path | None = None
    completed = False
    try:
        with handle:
            if before.st_size == 0:
                raise RescueError("Empty project file; nothing to rescue.")
            # Match an unchanged snapshot without writing another copy.
            if previous_digest is not None:
                digest = hashlib.sha256()
                while True:
                    check_cancel(cancel)
                    buf = handle.read(CHUNK)
                    if not buf:
                        break
                    digest.update(buf)
                verify_source(source, handle, before)
                if digest.hexdigest() == previous_digest:
                    return CopyResult(source, None, previous_digest, before.st_size)
                handle.seek(0)
            if shutil.disk_usage(destination).free < before.st_size:
                raise RescueError("Not enough free space at the destination.")
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            folder = Path(tempfile.mkdtemp(prefix=f"PR-{stamp}-", dir=destination))
            partial = folder / ".projectrescue-partial"
            target = folder / source.name
            digest = hashlib.sha256()
            total = 0
            with partial.open("xb") as output:
                while True:
                    check_cancel(cancel)
                    buf = handle.read(CHUNK)
                    if not buf:
                        break
                    output.write(buf)
                    digest.update(buf)
                    total += len(buf)
                output.flush()
                os.fsync(output.fileno())
            verify_source(source, handle, before)
            if total != before.st_size or hash_file(partial, cancel) != digest.hexdigest():
                raise RescueError("Copy verification failed.")
            check_cancel(cancel)
            verify_source(source, handle, before)
            # The directory is unique. An exclusive destination creation also protects
            # against accidental name collisions; rename only after this check.
            # Using a hard link publishes the completed file without replacing anything.
            try:
                os.link(partial, target)
            except OSError:
                # FAT/exFAT and some network disks do not support hard links. A unique
                # directory plus exclusive copy preserves no-overwrite semantics there.
                created = False
                try:
                    with partial.open("rb") as reader, target.open("xb") as writer:
                        created = True
                        while True:
                            check_cancel(cancel)
                            buf = reader.read(CHUNK)
                            if not buf:
                                break
                            writer.write(buf)
                        writer.flush()
                        os.fsync(writer.fileno())
                    if hash_file(target, cancel) != digest.hexdigest():
                        raise RescueError("Published copy verification failed.")
                except BaseException:
                    if created:
                        target.unlink(missing_ok=True)
                    raise
            completed = True
            partial.unlink()
            return CopyResult(source, target, digest.hexdigest(), total)
    finally:
        if not completed:
            if partial is not None:
                try:
                    partial.unlink(missing_ok=True)
                except OSError:
                    pass
            if folder is not None:
                try:
                    folder.rmdir()
                except OSError:
                    pass


@dataclass
class BatchResult:
    copied: list[CopyResult] = field(default_factory=list)
    unchanged: int = 0
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False


@dataclass
class BackupSession:
    paths: tuple[Path, ...]
    destination: Path
    digests: dict[str, str] = field(default_factory=dict)

    def run(self, cancel: Event | None = None,
            progress: Callable[[str], None] | None = None) -> BatchResult:
        return copy_batch(self.paths, self.destination, previous=self.digests,
                          cancel=cancel, progress=progress)


def copy_batch(paths: Iterable[Path], destination: Path, *,
               previous: dict[str, str] | None = None, cancel: Event | None = None,
               progress: Callable[[str], None] | None = None) -> BatchResult:
    result = BatchResult()
    seen = set()
    for path in paths:
        key = path_key(path)
        if key in seen:
            continue
        seen.add(key)
        try:
            check_cancel(cancel)
            if progress:
                progress(f"Copying {path.name}")
            copied = copy_verified(path, destination,
                                   previous_digest=previous.get(key) if previous is not None else None,
                                   cancel=cancel)
            if copied.output is None:
                result.unchanged += 1
            else:
                result.copied.append(copied)
            if previous is not None:
                previous[key] = copied.digest
        except Cancelled:
            result.cancelled = True
            break
        except (OSError, RescueError) as exc:
            result.errors.append(f"{path}: {exc}")
    return result
