"""Register and clean disposable workspace files. Uses only the standard library."""
import argparse
import fnmatch
import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path

FILE_ATTRIBUTE_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
IO_REPARSE_TAG_SYMLINK = getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C)
IO_REPARSE_TAG_MOUNT_POINT = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
LINK_REPARSE_TAGS = {IO_REPARSE_TAG_SYMLINK, IO_REPARSE_TAG_MOUNT_POINT}
GIT_BATCH_SIZE = 500
DURATION_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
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


def parse_duration_seconds(spec):
    match = re.fullmatch(r"([1-9]\d*)([smhd])", (spec or "").strip().lower())
    if not match:
        raise ValueError("duration must be a positive integer followed by s, m, h, or d (e.g. 7d, 24h)")
    return int(match.group(1)) * DURATION_UNITS[match.group(2)]


def load_workspace_config(root):
    """Load optional <root>/.agent-scratch.json with strict boundary validation."""
    config_path = root / ".agent-scratch.json"
    try:
        info = config_path.lstat()
    except FileNotFoundError:
        return {"skip_dirs": set(), "scratch_dirs": set(), "extra_patterns": []}
    if is_link_or_junction(info) or not stat.S_ISREG(info.st_mode):
        raise ValueError(".agent-scratch.json must be a regular file")
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid .agent-scratch.json: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError(".agent-scratch.json must contain a JSON object")

    def read_str_list(key):
        val = raw.get(key, [])
        if not isinstance(val, list) or not all(isinstance(item, str) and item.strip() for item in val):
            raise ValueError(f".agent-scratch.json field '{key}' must be a list of non-empty strings")
        return [item.strip() for item in val]

    return {
        "skip_dirs": {item.lower() for item in read_str_list("skip_dirs")},
        "scratch_dirs": {item.lower() for item in read_str_list("scratch_dirs")},
        "extra_patterns": [item.lower() for item in read_str_list("extra_patterns")],
    }


def infer_task_name(relative):
    parts = Path(relative).parts
    if len(parts) > 2 and parts[0] == ".scratch":
        return parts[1]
    return None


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
        "workspace TEXT, name TEXT, stamp TEXT, digest TEXT, "
        "display_name TEXT, task TEXT, registered_at INTEGER, "
        "PRIMARY KEY(workspace, name))"
    )
    columns = {row[1] for row in db.execute("PRAGMA table_info(files)").fetchall()}
    if "display_name" not in columns:
        db.execute("ALTER TABLE files ADD COLUMN display_name TEXT")
    if "task" not in columns:
        db.execute("ALTER TABLE files ADD COLUMN task TEXT")
    if "registered_at" not in columns:
        db.execute("ALTER TABLE files ADD COLUMN registered_at INTEGER")


def _select_rows(db, workspace):
    columns = {row[1] for row in db.execute("PRAGMA table_info(files)").fetchall()}
    if not columns:
        return []
    display_expr = "COALESCE(display_name, name)" if "display_name" in columns else "name"
    task_expr = "task" if "task" in columns else "NULL"
    ts_expr = "registered_at" if "registered_at" in columns else "NULL"
    return db.execute(
        f"SELECT name, stamp, digest, {display_expr}, {task_expr}, {ts_expr} "
        "FROM files WHERE workspace = ? ORDER BY name",
        (workspace,),
    ).fetchall()


def fetch_workspace_rows(db_path, workspace):
    if not db_path.exists():
        return []
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
        return _select_rows(db, workspace)


def filter_rows(rows, task=None):
    if not task:
        return rows
    return [row for row in rows if (row[4] or infer_task_name(row[3])) == task]


def inspect_registered_rows(root, rows):
    """Inspect registered rows with batched Git checks."""
    resolved = []
    valid_paths = []
    for name, expected_stamp, expected_digest, display, task, registered_at in rows:
        item = {
            "name": name,
            "display": display,
            "task": task or infer_task_name(display),
            "registered_at": registered_at,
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


def _collect_scratch_parent_candidates(root, paths):
    """Return deepest-first candidate directories strictly inside <root>/.scratch/."""
    scratch_root = root / ".scratch"
    try:
        scratch_info = scratch_root.lstat()
    except OSError:
        return []
    if is_link_or_junction(scratch_info) or not stat.S_ISDIR(scratch_info.st_mode):
        return []

    candidates = set()
    for path in paths:
        for parent in path.parents:
            if parent == scratch_root or parent == root:
                break
            if scratch_root in parent.parents:
                candidates.add(parent)
    return sorted(candidates, key=lambda d: len(d.parts), reverse=True)


def compute_prunable_scratch_dirs(root, paths_to_remove):
    """Return empty directories strictly under <root>/.scratch/ that would remain after removing paths."""
    removed_set = set(paths_to_remove)
    prunable_set = set()
    prunable_rel = []
    for directory in _collect_scratch_parent_candidates(root, removed_set):
        try:
            info = directory.lstat()
            if is_link_or_junction(info) or not stat.S_ISDIR(info.st_mode):
                continue
            children = list(directory.iterdir())
        except OSError:
            continue
        if all(child in removed_set or child in prunable_set for child in children):
            prunable_set.add(directory)
            prunable_rel.append(str(directory.relative_to(root)))
    return prunable_rel


def prune_empty_scratch_dirs(root, removed_paths):
    """Remove empty directories strictly under <root>/.scratch/ along removed file chains."""
    pruned = []
    for directory in _collect_scratch_parent_candidates(root, removed_paths):
        try:
            info = directory.lstat()
            if is_link_or_junction(info) or not stat.S_ISDIR(info.st_mode):
                continue
            directory.rmdir()
            pruned.append(str(directory.relative_to(root)))
        except OSError:
            continue
    return pruned


def show_status(root, db_path, workspace, task=None, as_json=False):
    rows = filter_rows(fetch_workspace_rows(db_path, workspace), task=task)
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
        if item["task"]:
            group = Path(".scratch") / item["task"] if parts and parts[0] == ".scratch" else Path(f"task:{item['task']}")
        else:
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
                            "task": entry["task"],
                            "registered_at": entry["registered_at"],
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


def candidate_reason(relative, extra_scratch_dirs=None, extra_patterns=None):
    folders = {part.lower() for part in relative.parts[:-1]}
    name = relative.name.lower()
    scratch_dirs = {".scratch", ".pytest_cache", "__pycache__"}
    if extra_scratch_dirs:
        scratch_dirs |= extra_scratch_dirs
    if folders & scratch_dirs:
        return "in a scratch or tool-cache directory"
    if relative.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}:
        if relative.stem.lower() in {"before", "after", "diff", "screenshot"} or folders & {"screenshots", "previews"}:
            return "comparison or screenshot naming"
    if name == "preview.html" or (name.endswith(".html") and "previews" in folders):
        return "HTML preview naming"
    if name in {"test.py", "repro.py", "debug.py"} and not folders & {"tests", "test"}:
        return "possible one-off script outside a test directory"
    if extra_patterns:
        rel_posix = relative.as_posix().lower()
        for pattern in extra_patterns:
            if fnmatch.fnmatch(name, pattern) or fnmatch.fnmatch(rel_posix, pattern):
                return f"matched config pattern ({pattern})"
    return None


def scan(root, db_path, workspace, summary=False, untracked_only=False, as_json=False):
    config = load_workspace_config(root)
    skipped_dirs = SCAN_SKIPPED_DIRS | config["skip_dirs"]
    raw_candidates = []
    errors_list = []

    def report_error(exc):
        errors_list.append(str(exc))
        if not as_json:
            print(f"SKIPPED {exc}", file=sys.stderr)

    for directory, folders, filenames in os.walk(root, onerror=report_error):
        base = Path(directory)
        allowed = []
        for folder in sorted(folders):
            if folder.lower() in skipped_dirs:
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
            reason = candidate_reason(relative, config["scratch_dirs"], config["extra_patterns"])
            if not reason:
                continue
            try:
                info = path.lstat()
            except OSError as exc:
                report_error(exc)
                continue
            if stat.S_ISREG(info.st_mode) and not is_link_or_junction(info):
                raw_candidates.append((path, relative, info.st_size, reason))

    tracked_set, git_errors = batch_git_tracked([item[0] for item in raw_candidates])
    seen_git_errs = set()
    for err in git_errors.values():
        err_msg = str(err)
        if err_msg not in seen_git_errs:
            seen_git_errs.add(err_msg)
            report_error(err_msg)
    registered_keys = {row[0] for row in fetch_workspace_rows(db_path, workspace)}

    groups = {}
    candidates = []
    count = total = 0
    for path, relative, size, reason in raw_candidates:
        if path in git_errors:
            is_tracked = None
        else:
            is_tracked = path in tracked_set
        if untracked_only and is_tracked is not False:
            continue
        is_registered = os.path.normcase(str(relative)) in registered_keys
        entry = {
            "path": str(relative),
            "size": size,
            "reason": reason,
            "tracked": is_tracked,
            "registered": is_registered,
        }
        if summary:
            number, group_bytes, examples = groups.get(reason, (0, 0, []))
            if len(examples) < 3:
                examples.append(entry)
            groups[reason] = number + 1, group_bytes + size, examples
        elif as_json:
            candidates.append(entry)
        else:
            tags = []
            if is_tracked:
                tags.append("tracked")
            if is_registered:
                tags.append("registered")
            suffix = f"\t[{','.join(tags)}]" if tags else ""
            print(f"{size}\t{relative}\t{reason}{suffix}")
        count += 1
        total += size

    if as_json:
        if summary:
            payload = {
                "workspace": str(root),
                "groups": [
                    {
                        "reason": reason,
                        "files": number,
                        "bytes": group_bytes,
                        "examples": [
                            {
                                "path": ex["path"],
                                "size": ex["size"],
                                "tracked": ex["tracked"],
                                "registered": ex["registered"],
                            }
                            for ex in examples
                        ],
                    }
                    for reason, (number, group_bytes, examples) in groups.items()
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

    for reason, (number, group_bytes, examples) in groups.items():
        print(f"{reason}: files={number} bytes={group_bytes}")
        for ex in examples:
            tags = []
            if ex["tracked"]:
                tags.append("tracked")
            if ex["registered"]:
                tags.append("registered")
            suffix = f"\t[{','.join(tags)}]" if tags else ""
            print(f"  {ex['size']}\t{ex['path']}{suffix}")
    print(f"candidates={count} bytes={total} errors={len(errors_list)}")


def register_files(root, db_path, workspace, files, task=None, as_json=False):
    resolved = []
    seen_keys = set()
    for name in files:
        path, info = regular_path(root, name)
        if path == db_path or db_path.parent in path.parents:
            raise ValueError("registry is protected")
        key = os.path.normcase(str(path.relative_to(root)))
        if key in seen_keys:
            continue
        seen_keys.add(key)
        resolved.append((path, info))

    tracked, git_errors = batch_git_tracked([path for path, _ in resolved])
    now = int(time.time())
    entries = []
    for path, info in resolved:
        if path in git_errors:
            raise git_errors[path]
        if path in tracked:
            raise ValueError("tracked by Git")
        stamp, digest = hash_file(path, info)
        rel = path.relative_to(root)
        rel_str = str(rel)
        entry_task = task if task is not None else infer_task_name(rel)
        entries.append((os.path.normcase(rel_str), stamp, digest, rel_str, entry_task, now))

    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path, timeout=30)) as db, db:
        ensure_schema(db)
        db.execute("BEGIN IMMEDIATE")
        for key_name, stamp, digest, display_name, entry_task, registered_at in entries:
            db.execute(
                "INSERT OR REPLACE INTO files "
                "(workspace, name, stamp, digest, display_name, task, registered_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (workspace, key_name, stamp, digest, display_name, entry_task, registered_at),
            )

    if as_json:
        print(
            json.dumps(
                {
                    "workspace": str(root),
                    "registered": [display for _, _, _, display, _, _ in entries],
                    "task": task,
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
    seen_targets = set()
    for f in files:
        rel = normalize_relative(f)
        key = os.path.normcase(str(rel))
        if key in seen_targets:
            continue
        seen_targets.add(key)
        normalized_targets.append((key, str(rel)))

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


def _age_skip_reason(registered_at, min_age_seconds, now):
    if min_age_seconds is None:
        return None
    if registered_at is None:
        return "unknown registration age"
    if (now - registered_at) < min_age_seconds:
        return "newer than age threshold"
    return None


def clean_files(
    root,
    db_path,
    workspace,
    preview=False,
    task=None,
    min_age_seconds=None,
    prune_empty_dirs=False,
    as_json=False,
):
    now = int(time.time())
    if preview:
        rows = filter_rows(fetch_workspace_rows(db_path, workspace), task=task)
        if not rows:
            if as_json:
                print(
                    json.dumps(
                        {
                            "workspace": str(root),
                            "preview": True,
                            "items": [],
                            "pruned_dirs": [],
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
        eligible_paths = []
        for entry in inspected:
            display = entry["display"]
            state = entry["state"]
            age_reason = _age_skip_reason(entry["registered_at"], min_age_seconds, now)
            if state == "missing":
                counts["missing"] += 1
                items.append({"path": display, "action": "missing", "reason": "file not found"})
                if not as_json:
                    print("MISSING", display)
            elif age_reason is not None:
                counts["kept"] += 1
                items.append({"path": display, "action": "kept", "reason": age_reason})
                if not as_json:
                    print("KEPT", display, age_reason)
            elif state == "eligible":
                counts["eligible"] += 1
                if entry["path"] is not None:
                    eligible_paths.append(entry["path"])
                items.append({"path": display, "action": "eligible", "reason": None})
                if not as_json:
                    print("ELIGIBLE", display)
            else:
                counts["kept"] += 1
                reason = entry["detail"] or state
                items.append({"path": display, "action": "kept", "reason": reason})
                if not as_json:
                    print("KEPT", display, reason)
        pruned_dirs = compute_prunable_scratch_dirs(root, eligible_paths) if prune_empty_dirs else []
        if as_json:
            print(
                json.dumps(
                    {
                        "workspace": str(root),
                        "preview": True,
                        "items": items,
                        "pruned_dirs": pruned_dirs,
                        "counts": counts,
                    },
                    ensure_ascii=False,
                )
            )
        else:
            for directory in pruned_dirs:
                print("WOULD_PRUNE_DIR", directory)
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
                        "pruned_dirs": [],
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
    removed_paths = []
    with closing(sqlite3.connect(db_path, timeout=30)) as db, db:
        ensure_schema(db)
        db.execute("BEGIN IMMEDIATE")
        rows = filter_rows(_select_rows(db, workspace), task=task)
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
            age_reason = _age_skip_reason(entry["registered_at"], min_age_seconds, now)
            if age_reason is not None:
                counts["kept"] += 1
                items.append({"path": display, "action": "kept", "reason": age_reason})
                if not as_json:
                    print("KEPT", display, age_reason)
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
                removed_paths.append(path)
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

    pruned_dirs = prune_empty_scratch_dirs(root, removed_paths) if prune_empty_dirs else []
    if as_json:
        print(
            json.dumps(
                {
                    "workspace": str(root),
                    "preview": False,
                    "items": items,
                    "pruned_dirs": pruned_dirs,
                    "counts": counts,
                },
                ensure_ascii=False,
            )
        )
    else:
        for directory in pruned_dirs:
            print("PRUNED_DIR", directory)
        print(" ".join(f"{key}={value}" for key, value in counts.items()))


def run(args):
    root = Path(args.workspace).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("workspace must be a directory")
    state = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "state")
    db_path = state / "agent-scratch" / "registry.sqlite3"
    workspace = os.path.normcase(str(root))

    if args.command == "scan":
        scan(
            root,
            db_path,
            workspace,
            summary=args.summary,
            untracked_only=args.untracked_only,
            as_json=args.json,
        )
        return 0
    if args.command == "status":
        show_status(root, db_path, workspace, task=args.task, as_json=args.json)
        return 0
    if args.command == "register":
        register_files(root, db_path, workspace, args.files, task=args.task, as_json=args.json)
        return 0
    if args.command == "unregister":
        unregister_files(root, db_path, workspace, args.files, prune_missing=args.missing, as_json=args.json)
        return 0
    if args.command == "clean":
        min_age = parse_duration_seconds(args.older_than) if args.older_than else None
        clean_files(
            root,
            db_path,
            workspace,
            preview=args.preview,
            task=args.task,
            min_age_seconds=min_age,
            prune_empty_dirs=args.prune_empty_dirs,
            as_json=args.json,
        )
        return 0
    raise ValueError(f"unknown command: {args.command}")


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", default=".", help="workspace root (default: current directory)")
    commands = parser.add_subparsers(dest="command", required=True)

    status_parser = commands.add_parser("status", help="show registered artifacts and their current state")
    status_parser.add_argument("--task", help="filter registered entries by task name")
    status_parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")

    scan_parser = commands.add_parser("scan", help="scan workspace for candidate leftover files")
    scan_parser.add_argument(
        "--summary", action="store_true", help="show totals and up to three paths per reason"
    )
    scan_parser.add_argument(
        "--untracked-only", action="store_true", help="omit candidates already tracked by Git"
    )
    scan_parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")

    register_parser = commands.add_parser("register", help="register disposable files for later cleanup")
    register_parser.add_argument("--task", help="optional task label for grouping and selective cleanup")
    register_parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    register_parser.add_argument("files", nargs="+")

    unregister_parser = commands.add_parser("unregister", help="remove files from registry without deleting them")
    unregister_parser.add_argument(
        "--missing", action="store_true", help="prune registered entries whose files no longer exist"
    )
    unregister_parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    unregister_parser.add_argument("files", nargs="*")

    clean_parser = commands.add_parser("clean", help="preview or delete eligible registered files")
    clean_parser.add_argument(
        "--preview", "--dry-run", "-n", dest="preview", action="store_true",
        help="list actions without deleting files"
    )
    clean_parser.add_argument("--task", help="only clean entries belonging to this task")
    clean_parser.add_argument(
        "--older-than", help="only clean entries registered at least this long ago (e.g. 7d, 24h, 30m)"
    )
    clean_parser.add_argument(
        "--prune-empty-dirs",
        action="store_true",
        help="remove empty directories strictly under .scratch/ after deleting files",
    )
    clean_parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    return parser


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass
    try:
        sys.exit(run(build_parser().parse_args()))
    except (OSError, ValueError, sqlite3.Error, GitCheckError) as error:
        sys.exit(str(error))
