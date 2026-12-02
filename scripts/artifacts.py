"""Register and clean disposable workspace files. Uses only the standard library."""
import argparse
import hashlib
import json
import os
import sqlite3
import stat
import subprocess
import sys
from contextlib import closing
from pathlib import Path

FILE_ATTRIBUTE_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
IO_REPARSE_TAG_SYMLINK = getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C)
IO_REPARSE_TAG_MOUNT_POINT = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
LINK_REPARSE_TAGS = {IO_REPARSE_TAG_SYMLINK, IO_REPARSE_TAG_MOUNT_POINT}
GIT_BATCH_SIZE = 500
SCAN_SKIPPED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    ".next",
    "target",
    ".tox",
}


class GitCheckError(RuntimeError):
    """Raised when Git tracking status cannot be verified."""


def is_link_or_junction(info):
    if stat.S_ISLNK(info.st_mode):
        return True
    attrs = getattr(info, "st_file_attributes", 0)
    if attrs & FILE_ATTRIBUTE_REPARSE_POINT:
        tag = getattr(info, "st_reparse_tag", 0)
        return tag == 0 or tag in LINK_REPARSE_TAGS
    return False


def fingerprint(path, info=None):
    info = info if info is not None else path.lstat()
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def normalize_relative(name):
    relative = Path(name)
    if relative.anchor or not relative.parts or any(
        part == ".." or part.lower() == ".git" or ":" in part for part in relative.parts
    ):
        raise ValueError("expected a workspace-relative file path")
    return relative


def regular_path(root, name):
    relative = normalize_relative(name)
    path = root
    info = None
    for part in relative.parts:
        path = path / part
        info = path.lstat()
        if is_link_or_junction(info):
            raise ValueError("link or reparse point")
    if info is None or not stat.S_ISREG(info.st_mode) or path.resolve(strict=True) != path:
        raise ValueError("expected a regular file")
    return path, info


def find_git_root(path, marker_cache):
    for parent in path.parents:
        has_marker = marker_cache.get(parent)
        if has_marker is None:
            marker = parent / ".git"
            has_marker = marker.exists() or marker.is_symlink()
            marker_cache[parent] = has_marker
        if has_marker:
            return parent
    return None


def batch_git_tracked(paths):
    """Return (tracked_set, errors_by_path) for resolved regular file paths."""
    tracked = set()
    errors = {}
    marker_cache = {}
    by_repo = {}
    for path in paths:
        git_root = find_git_root(path, marker_cache)
        if git_root is not None:
            by_repo.setdefault(git_root, []).append(path)

    for git_root, repo_paths in by_repo.items():
        rel_map = {}
        for path in repo_paths:
            rel_posix = path.relative_to(git_root).as_posix()
            rel_map[os.path.normcase(rel_posix)] = (path, rel_posix)

        rel_list = [rel_posix for _, rel_posix in rel_map.values()]
        for start in range(0, len(rel_list), GIT_BATCH_SIZE):
            batch = rel_list[start : start + GIT_BATCH_SIZE]
            try:
                result = subprocess.run(
                    ["git", "--literal-pathspecs", "-C", str(git_root), "ls-files", "-z", "--cached", "--", *batch],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            except FileNotFoundError:
                err = GitCheckError("git executable not found")
                for path in repo_paths:
                    errors[path] = err
                break
            except OSError as exc:
                err = GitCheckError(f"git check failed: {exc}")
                for path in repo_paths:
                    errors[path] = err
                break

            if result.returncode != 0:
                detail = result.stderr.decode("utf-8", errors="replace").strip()
                msg = f"git check failed: {detail}" if detail else f"git exited with status {result.returncode}"
                err = GitCheckError(msg)
                for path in repo_paths:
                    errors[path] = err
                break

            for raw_entry in result.stdout.split(b"\x00"):
                if not raw_entry:
                    continue
                entry = Path(os.fsdecode(raw_entry)).as_posix()
                matched = rel_map.get(os.path.normcase(entry))
                if matched is not None:
                    tracked.add(matched[0])

    return tracked, errors


def hash_file(path, info=None):
    before = fingerprint(path, info)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if before != fingerprint(path):
        raise ValueError("changed during inspection")
    return repr(before), digest.hexdigest()


def ensure_schema(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS files ("
        "workspace TEXT, name TEXT, stamp TEXT, digest TEXT, display_name TEXT, "
        "PRIMARY KEY(workspace, name))"
    )
    columns = {row[1] for row in db.execute("PRAGMA table_info(files)").fetchall()}
    if "display_name" not in columns:
        db.execute("ALTER TABLE files ADD COLUMN display_name TEXT")


def fetch_workspace_rows(db_path, workspace):
    if not db_path.exists():
        return []
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(files)").fetchall()}
        if not columns:
            return []
        if "display_name" in columns:
            return db.execute(
                "SELECT name, stamp, digest, COALESCE(display_name, name) "
                "FROM files WHERE workspace = ? ORDER BY name",
                (workspace,),
            ).fetchall()
        rows = db.execute(
            "SELECT name, stamp, digest FROM files WHERE workspace = ? ORDER BY name",
            (workspace,),
        ).fetchall()
        return [(name, stamp, digest, name) for name, stamp, digest in rows]


def inspect_registered_rows(root, rows):
    """Inspect registered rows with batched Git checks.

    Returns list of dicts with keys:
      name, display, expected_stamp, expected_digest, path, size, state, detail, stamp, digest
    """
    resolved = []
    valid_paths = []
    for name, expected_stamp, expected_digest, display in rows:
        item = {
            "name": name,
            "display": display,
            "expected_stamp": expected_stamp,
            "expected_digest": expected_digest,
            "path": None,
            "info": None,
            "size": None,
            "state": None,
            "detail": None,
            "stamp": None,
            "digest": None,
        }
        try:
            path, info = regular_path(root, display)
            item["path"] = path
            item["info"] = info
            item["size"] = info.st_size
            valid_paths.append(path)
        except FileNotFoundError:
            item["state"] = "missing"
        except (OSError, ValueError) as exc:
            item["state"] = "unverified"
            item["detail"] = str(exc)
        resolved.append(item)

    tracked, git_errors = batch_git_tracked(valid_paths)

    for item in resolved:
        if item["state"] is not None:
            continue
        path = item["path"]
        if path in git_errors:
            item["state"] = "unverified"
            item["detail"] = str(git_errors[path])
            continue
        if path in tracked:
            item["state"] = "tracked"
            item["detail"] = "tracked by Git"
            continue
        try:
            stamp, digest = hash_file(path, item["info"])
            item["stamp"] = stamp
            item["digest"] = digest
            if (stamp, digest) == (item["expected_stamp"], item["expected_digest"]):
                item["state"] = "eligible"
            else:
                item["state"] = "modified"
                item["detail"] = "modified or replaced"
        except FileNotFoundError:
            item["state"] = "missing"
        except (OSError, ValueError) as exc:
            item["state"] = "unverified"
            item["detail"] = str(exc)

    return resolved


def show_status(root, db_path, workspace, as_json=False):
    rows = fetch_workspace_rows(db_path, workspace)
    if not rows:
        if as_json:
            print(json.dumps({"workspace": str(root), "groups": [], "total_registered": 0}, ensure_ascii=False))
        else:
            print("0 registered files")
        return

    inspected = inspect_registered_rows(root, rows)
    groups = {}
    for item in inspected:
        display = item["display"]
        parts = Path(display).parts
        group = Path(*parts[:2]) if len(parts) > 2 and parts[0] == ".scratch" else Path(display).parent
        groups.setdefault(group, []).append(item)

    if as_json:
        payload = {
            "workspace": str(root),
            "groups": [
                {
                    "group": str(group),
                    "files": len(entries),
                    "known_bytes": sum(entry["size"] for entry in entries if entry["size"] is not None),
                    "entries": [
                        {
                            "path": entry["display"],
                            "state": entry["state"],
                            "size": entry["size"],
                            "detail": entry["detail"],
                        }
                        for entry in entries
                    ],
                }
                for group, entries in groups.items()
            ],
            "total_registered": len(rows),
        }
        print(json.dumps(payload, ensure_ascii=False))
        return

    for group, entries in groups.items():
        total = sum(entry["size"] for entry in entries if entry["size"] is not None)
        print(f"{group}: files={len(entries)} known_bytes={total}")
        for entry in entries:
            label = (
                f"unverified ({entry['detail']})"
                if entry["state"] == "unverified" and entry["detail"]
                else entry["state"]
            )
            size_str = entry["size"] if entry["size"] is not None else "-"
            print(f"  {label}\t{size_str}\t{entry['display']}")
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


def scan(root, summary=False, as_json=False):
    groups = {}
    candidates = []
    errors_list = []
    count = total = 0

    def report_error(exc):
        errors_list.append(str(exc))
        if not as_json:
            print(f"SKIPPED {exc}", file=sys.stderr)

    for directory, folders, filenames in os.walk(root, onerror=report_error):
        base = Path(directory)
        allowed = []
        for folder in sorted(folders):
            if folder.lower() in SCAN_SKIPPED_DIRS:
                continue
            try:
                info = (base / folder).lstat()
                if not is_link_or_junction(info):
                    allowed.append(folder)
            except OSError as exc:
                report_error(exc)
        folders[:] = allowed
        for filename in sorted(filenames):
            path = base / filename
            relative = path.relative_to(root)
            reason = candidate_reason(relative)
            if not reason:
                continue
            try:
                info = path.lstat()
            except OSError as exc:
                report_error(exc)
                continue
            if stat.S_ISREG(info.st_mode) and not is_link_or_junction(info):
                if summary:
                    number, size, examples = groups.get(reason, (0, 0, []))
                    if len(examples) < 3:
                        examples.append((relative, info.st_size))
                    groups[reason] = number + 1, size + info.st_size, examples
                elif as_json:
                    candidates.append({"path": str(relative), "size": info.st_size, "reason": reason})
                else:
                    print(f"{info.st_size}\t{relative}\t{reason}")
                count += 1
                total += info.st_size

    if as_json:
        if summary:
            payload = {
                "workspace": str(root),
                "groups": [
                    {
                        "reason": reason,
                        "files": number,
                        "bytes": size,
                        "examples": [{"path": str(ex), "size": ex_size} for ex, ex_size in examples],
                    }
                    for reason, (number, size, examples) in groups.items()
                ],
                "total_candidates": count,
                "total_bytes": total,
                "errors": errors_list,
            }
        else:
            payload = {
                "workspace": str(root),
                "candidates": candidates,
                "total_candidates": count,
                "total_bytes": total,
                "errors": errors_list,
            }
        print(json.dumps(payload, ensure_ascii=False))
        return

    for reason, (number, size, examples) in groups.items():
        print(f"{reason}: files={number} bytes={size}")
        for example, example_size in examples:
            print(f"  {example_size}\t{example}")
    print(f"candidates={count} bytes={total} errors={len(errors_list)}")


def register_files(root, db_path, workspace, files, as_json=False):
    resolved = []
    for name in files:
        path, info = regular_path(root, name)
        if path == db_path or db_path.parent in path.parents:
            raise ValueError("registry is protected")
        resolved.append((path, info))

    tracked, git_errors = batch_git_tracked([path for path, _ in resolved])
    entries = []
    for path, info in resolved:
        if path in git_errors:
            raise git_errors[path]
        if path in tracked:
            raise ValueError("tracked by Git")
        stamp, digest = hash_file(path, info)
        rel_str = str(path.relative_to(root))
        entries.append((os.path.normcase(rel_str), stamp, digest, rel_str))

    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path, timeout=30)) as db, db:
        ensure_schema(db)
        db.execute("BEGIN IMMEDIATE")
        for key_name, stamp, digest, display_name in entries:
            db.execute(
                "INSERT OR REPLACE INTO files (workspace, name, stamp, digest, display_name) "
                "VALUES (?, ?, ?, ?, ?)",
                (workspace, key_name, stamp, digest, display_name),
            )

    if as_json:
        print(
            json.dumps(
                {
                    "workspace": str(root),
                    "registered": [display for _, _, _, display in entries],
                    "count": len(entries),
                },
                ensure_ascii=False,
            )
        )
    else:
        print(f"Registered {len(entries)} file(s)")


def unregister_files(root, db_path, workspace, files, prune_missing=False, as_json=False):
    if not files and not prune_missing:
        raise ValueError("specify one or more files or --missing")

    if not db_path.exists():
        not_found = [str(normalize_relative(f)) for f in files]
        if as_json:
            print(
                json.dumps(
                    {
                        "workspace": str(root),
                        "unregistered": [],
                        "not_found": not_found,
                        "missing_pruned": [],
                        "counts": {"unregistered": 0, "not_found": len(not_found), "missing_pruned": 0},
                    },
                    ensure_ascii=False,
                )
            )
        else:
            print("0 registered files")
        return

    normalized_targets = []
    for f in files:
        rel = normalize_relative(f)
        normalized_targets.append((os.path.normcase(str(rel)), str(rel)))

    unregistered = []
    not_found = []
    missing_pruned = []

    with closing(sqlite3.connect(db_path, timeout=30)) as db, db:
        ensure_schema(db)
        db.execute("BEGIN IMMEDIATE")
        for key_name, display in normalized_targets:
            row = db.execute(
                "SELECT COALESCE(display_name, name) FROM files WHERE workspace = ? AND name = ?",
                (workspace, key_name),
            ).fetchone()
            if row is None:
                not_found.append(display)
            else:
                db.execute("DELETE FROM files WHERE workspace = ? AND name = ?", (workspace, key_name))
                unregistered.append(row[0])

        if prune_missing:
            rows = db.execute(
                "SELECT name, COALESCE(display_name, name) FROM files WHERE workspace = ? ORDER BY name",
                (workspace,),
            ).fetchall()
            for key_name, display in rows:
                try:
                    regular_path(root, display)
                except FileNotFoundError:
                    db.execute("DELETE FROM files WHERE workspace = ? AND name = ?", (workspace, key_name))
                    missing_pruned.append(display)
                except (OSError, ValueError):
                    continue

    counts = {
        "unregistered": len(unregistered),
        "not_found": len(not_found),
        "missing_pruned": len(missing_pruned),
    }
    if as_json:
        print(
            json.dumps(
                {
                    "workspace": str(root),
                    "unregistered": unregistered,
                    "not_found": not_found,
                    "missing_pruned": missing_pruned,
                    "counts": counts,
                },
                ensure_ascii=False,
            )
        )
        return

    for item in unregistered:
        print("UNREGISTERED", item)
    for item in missing_pruned:
        print("PRUNED_MISSING", item)
    for item in not_found:
        print("NOT_FOUND", item)
    print(" ".join(f"{key}={value}" for key, value in counts.items()))


def clean_files(root, db_path, workspace, preview=False, as_json=False):
    if preview:
        rows = fetch_workspace_rows(db_path, workspace)
        if not rows:
            if as_json:
                print(
                    json.dumps(
                        {
                            "workspace": str(root),
                            "preview": True,
                            "items": [],
                            "counts": {"removed": 0, "eligible": 0, "missing": 0, "kept": 0},
                        },
                        ensure_ascii=False,
                    )
                )
            else:
                print("0 registered files")
            return

        inspected = inspect_registered_rows(root, rows)
        counts = {"removed": 0, "eligible": 0, "missing": 0, "kept": 0}
        items = []
        for entry in inspected:
            display = entry["display"]
            state = entry["state"]
            if state == "eligible":
                counts["eligible"] += 1
                items.append({"path": display, "action": "eligible", "reason": None})
                if not as_json:
                    print("ELIGIBLE", display)
            elif state == "missing":
                counts["missing"] += 1
                items.append({"path": display, "action": "missing", "reason": "file not found"})
                if not as_json:
                    print("MISSING", display)
            else:
                counts["kept"] += 1
                reason = entry["detail"] or state
                items.append({"path": display, "action": "kept", "reason": reason})
                if not as_json:
                    print("KEPT", display, reason)

        if as_json:
            print(json.dumps({"workspace": str(root), "preview": True, "items": items, "counts": counts}, ensure_ascii=False))
        else:
            print(" ".join(f"{key}={value}" for key, value in counts.items()))
        return

    if not db_path.exists():
        if as_json:
            print(
                json.dumps(
                    {
                        "workspace": str(root),
                        "preview": False,
                        "items": [],
                        "counts": {"removed": 0, "eligible": 0, "missing": 0, "kept": 0},
                    },
                    ensure_ascii=False,
                )
            )
        else:
            print("0 registered files")
        return

    counts = {"removed": 0, "eligible": 0, "missing": 0, "kept": 0}
    items = []
    with closing(sqlite3.connect(db_path, timeout=30)) as db, db:
        ensure_schema(db)
        db.execute("BEGIN IMMEDIATE")
        rows = db.execute(
            "SELECT name, stamp, digest, COALESCE(display_name, name) "
            "FROM files WHERE workspace = ? ORDER BY name",
            (workspace,),
        ).fetchall()
        inspected = inspect_registered_rows(root, rows)
        for entry in inspected:
            key_name = entry["name"]
            display = entry["display"]
            state = entry["state"]
            if state == "missing":
                counts["missing"] += 1
                items.append({"path": display, "action": "missing", "reason": "file not found"})
                db.execute("DELETE FROM files WHERE workspace = ? AND name = ?", (workspace, key_name))
                continue
            if state != "eligible":
                counts["kept"] += 1
                reason = entry["detail"] or state
                items.append({"path": display, "action": "kept", "reason": reason})
                if not as_json:
                    print("KEPT", display, reason)
                continue

            path = entry["path"]
            try:
                if repr(fingerprint(path)) != entry["stamp"]:
                    raise ValueError("changed during cleanup")
                path.unlink()
                counts["removed"] += 1
                items.append({"path": display, "action": "removed", "reason": None})
                if not as_json:
                    print("REMOVED", display)
                db.execute("DELETE FROM files WHERE workspace = ? AND name = ?", (workspace, key_name))
            except FileNotFoundError:
                counts["missing"] += 1
                items.append({"path": display, "action": "missing", "reason": "file not found"})
                db.execute("DELETE FROM files WHERE workspace = ? AND name = ?", (workspace, key_name))
            except (OSError, ValueError) as exc:
                counts["kept"] += 1
                items.append({"path": display, "action": "kept", "reason": str(exc)})
                if not as_json:
                    print("KEPT", display, exc)

    if as_json:
        print(json.dumps({"workspace": str(root), "preview": False, "items": items, "counts": counts}, ensure_ascii=False))
    else:
        print(" ".join(f"{key}={value}" for key, value in counts.items()))


def run(args):
    root = Path(args.workspace).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("workspace must be a directory")
    state = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "state")
    db_path = state / "agent-scratch" / "registry.sqlite3"
    workspace = os.path.normcase(str(root))

    if args.command == "scan":
        scan(root, summary=args.summary, as_json=args.json)
        return 0
    if args.command == "status":
        show_status(root, db_path, workspace, as_json=args.json)
        return 0
    if args.command == "register":
        register_files(root, db_path, workspace, args.files, as_json=args.json)
        return 0
    if args.command == "unregister":
        unregister_files(root, db_path, workspace, args.files, prune_missing=args.missing, as_json=args.json)
        return 0
    if args.command == "clean":
        clean_files(root, db_path, workspace, preview=args.preview, as_json=args.json)
        return 0
    raise ValueError(f"unknown command: {args.command}")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", default=".", help="workspace root (default: current directory)")
    commands = parser.add_subparsers(dest="command", required=True)

    status_parser = commands.add_parser("status", help="show registered artifacts and their current state")
    status_parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")

    scan_parser = commands.add_parser("scan", help="scan workspace for candidate leftover files")
    scan_parser.add_argument(
        "--summary", action="store_true", help="show totals and up to three paths per reason"
    )
    scan_parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")

    register_parser = commands.add_parser("register", help="register disposable files for later cleanup")
    register_parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    register_parser.add_argument("files", nargs="+")

    unregister_parser = commands.add_parser("unregister", help="remove files from registry without deleting them")
    unregister_parser.add_argument(
        "--missing", action="store_true", help="prune registered entries whose files no longer exist"
    )
    unregister_parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    unregister_parser.add_argument("files", nargs="*")

    clean_parser = commands.add_parser("clean", help="preview or delete eligible registered files")
    clean_parser.add_argument("--preview", "--dry-run", "-n", dest="preview", action="store_true", help="list actions without deleting files")
    clean_parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    return parser


if __name__ == "__main__":
    try:
        sys.exit(run(build_parser().parse_args()))
    except (OSError, ValueError, sqlite3.Error, GitCheckError) as error:
        sys.exit(str(error))
