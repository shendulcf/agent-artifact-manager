"""Register and clean disposable workspace files. Uses only the standard library."""
import argparse
import hashlib
import os
import sqlite3
import stat
import subprocess
import sys
from contextlib import closing
from pathlib import Path


def fingerprint(path):
    info = path.lstat()
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def regular_path(root, name):
    relative = Path(name)
    if relative.anchor or not relative.parts or any(
        part == ".." or part.lower() == ".git" or ":" in part for part in relative.parts
    ):
        raise ValueError("expected a workspace-relative file path")
    path = root
    for part in relative.parts:
        path = path / part
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 1024:
            raise ValueError("link or reparse point")
    if not stat.S_ISREG(info.st_mode) or path.resolve(strict=True) != path:
        raise ValueError("expected a regular file")
    return path


def inspect_file(root, name):
    path = regular_path(root, name)
    if any((parent / ".git").exists() or (parent / ".git").is_symlink()
           for parent in path.parents):
        result = subprocess.run(
            ["git", "--literal-pathspecs", "-C", str(path.parent), "ls-files",
             "--cached", "--", path.name], check=True, stdout=subprocess.PIPE,
        )
        if result.stdout:
            raise ValueError("tracked by Git")
    before = fingerprint(path)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if before != fingerprint(path):
        raise ValueError("changed during inspection")
    return path, repr(before), digest.hexdigest()


def show_status(root, db_path, workspace):
    if not db_path.exists():
        print("0 registered files")
        return
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT name, stamp, digest FROM files WHERE workspace = ? ORDER BY name",
                          (workspace,)).fetchall()
    groups = {}
    for name, expected_stamp, expected_digest in rows:
        parts = Path(name).parts
        group = Path(*parts[:2]) if len(parts) > 2 and parts[0] == ".scratch" else Path(name).parent
        size = None
        try:
            path = regular_path(root, name)
            size = path.stat().st_size
            _, stamp, digest = inspect_file(root, name)
            label = "eligible" if (stamp, digest) == (expected_stamp, expected_digest) else "modified"
        except FileNotFoundError as exc:
            label = "missing" if size is None and exc.filename != "git" else "unverified"
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            label = "tracked" if str(exc) == "tracked by Git" else f"unverified ({exc})"
        groups.setdefault(group, []).append((name, label, size))
    for group, entries in groups.items():
        total = sum(size for _, _, size in entries if size is not None)
        print(f"{group}: files={len(entries)} known_bytes={total}")
        for name, label, size in entries:
            print(f"  {label}\t{size if size is not None else '-'}\t{name}")
    print(f"{len(rows)} registered files")


def candidate_reason(relative):
    folders = {part.lower() for part in relative.parts[:-1]}
    name = relative.name.lower()
    if folders & {".scratch", ".pytest_cache", "__pycache__"}:
        return "in a scratch or tool-cache directory"
    if relative.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
        if relative.stem.lower() in {"before", "after", "diff", "screenshot"} or folders & {"screenshots", "previews"}:
            return "comparison or screenshot naming"
    if name == "preview.html" or (name.endswith(".html") and "previews" in folders):
        return "HTML preview naming"
    if name in {"test.py", "repro.py", "debug.py"} and not folders & {"tests", "test"}:
        return "possible one-off script outside a test directory"
    return None


def scan(root, summary=False):
    groups = {}
    skipped = {".git", ".hg", ".svn", "node_modules", ".venv", "venv"}
    count = total = errors = 0

    def report_error(exc):
        nonlocal errors
        errors += 1
        print(f"SKIPPED {exc}", file=sys.stderr)

    for directory, folders, filenames in os.walk(root, onerror=report_error):
        base = Path(directory)
        allowed = []
        for folder in sorted(folders):
            if folder.lower() in skipped:
                continue
            try:
                info = (base / folder).lstat()
                if not stat.S_ISLNK(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 1024:
                    allowed.append(folder)
            except OSError as exc:
                report_error(exc)
        folders[:] = allowed
        for filename in sorted(filenames):
            path = base / filename
            relative = path.relative_to(root)
            reason = candidate_reason(Path(root.name) / relative)
            if not reason:
                continue
            try:
                info = path.lstat()
            except OSError as exc:
                report_error(exc)
                continue
            if stat.S_ISREG(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 1024:
                if summary:
                    number, size, examples = groups.get(reason, (0, 0, []))
                    if len(examples) < 3:
                        examples.append((relative, info.st_size))
                    groups[reason] = number + 1, size + info.st_size, examples
                else:
                    print(f"{info.st_size}\t{relative}\t{reason}")
                count += 1
                total += info.st_size
    for reason, (number, size, examples) in groups.items():
        print(f"{reason}: files={number} bytes={size}")
        for example, example_size in examples:
            print(f"  {example_size}\t{example}")
    print(f"candidates={count} bytes={total} errors={errors}")


def run(args):
    root = Path(args.workspace).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("workspace must be a directory")
    state = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "state")
    db_path = state / "artifact-hygiene" / "registry.sqlite3"
    workspace = os.path.normcase(str(root))
    if args.command == "scan":
        scan(root, args.summary)
        return 0
    if args.command == "status":
        show_status(root, db_path, workspace)
        return 0
    if args.command == "clean" and not db_path.exists():
        print("0 registered files")
        return 0
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path, timeout=30)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS files (workspace TEXT, name TEXT, "
                   "stamp TEXT, digest TEXT, PRIMARY KEY(workspace, name))")
        db.execute("BEGIN IMMEDIATE")
        if args.command == "register":
            for name in args.files:
                path, stamp, digest = inspect_file(root, name)
                if path == db_path or db_path.parent in path.parents:
                    raise ValueError("registry is protected")
                db.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?)",
                           (workspace, os.path.normcase(str(path.relative_to(root))), stamp, digest))
            print(f"Registered {len(args.files)} file(s)")
            return 0
        counts = {"removed": 0, "eligible": 0, "missing": 0, "kept": 0}
        rows = db.execute("SELECT name, stamp, digest FROM files WHERE workspace = ?",
                          (workspace,)).fetchall()
        for name, expected_stamp, expected_digest in rows:
            try:
                path, stamp, digest = inspect_file(root, name)
                if (stamp, digest) != (expected_stamp, expected_digest):
                    raise ValueError("modified or replaced")
                if args.preview:
                    counts["eligible"] += 1
                    print("ELIGIBLE", name)
                    continue
                if repr(fingerprint(path)) != stamp:
                    raise ValueError("changed during cleanup")
                path.unlink()
                counts["removed"] += 1
                print("REMOVED", name)
            except FileNotFoundError as exc:
                if exc.filename == "git" or (root / name).exists():
                    counts["kept"] += 1
                    print("KEPT", name, exc)
                    continue
                counts["missing"] += 1
            except (OSError, ValueError, subprocess.CalledProcessError) as exc:
                counts["kept"] += 1
                print("KEPT", name, exc)
                continue
            if not args.preview:
                db.execute("DELETE FROM files WHERE workspace = ? AND name = ?", (workspace, name))
        print(" ".join(f"{key}={value}" for key, value in counts.items()))
        return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", default=".", help="workspace root (default: current directory)")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser('status')
    commands.add_parser('scan').add_argument('--summary', action='store_true',
                                            help='show totals and up to three paths per reason')
    commands.add_parser("register").add_argument("files", nargs="+")
    commands.add_parser("clean").add_argument("--preview", action="store_true")
    try:
        sys.exit(run(parser.parse_args()))
    except (OSError, ValueError, sqlite3.Error, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
