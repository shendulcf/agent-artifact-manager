"""Unit and integration tests for scripts/artifacts.py (stdlib only)."""
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_DIR = REPO_ROOT / "skills" / "agent-scratch" / "scripts"
SCRIPT_PATH = SCRIPT_DIR / "artifacts.py"
sys.path.insert(0, str(SCRIPT_DIR))

import artifacts  # noqa: E402


class ArtifactsTestCase(unittest.TestCase):
    def setUp(self):
        self.tempdir_path = tempfile.mkdtemp()
        self.base = Path(self.tempdir_path).resolve()
        self.workspace = self.base / "project"
        self.workspace.mkdir()
        self.state_home = self.base / "state_home"
        self.state_home.mkdir()

    def tearDown(self):
        def _clear_readonly(func, path, _exc_info):
            try:
                os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
                func(path)
            except OSError:
                pass

        if os.path.exists(self.tempdir_path):
            shutil.rmtree(self.tempdir_path, onerror=_clear_readonly)

    def run_cli(self, *args, workspace=None, env_override=None):
        env = os.environ.copy()
        env["HOME"] = str(self.state_home)
        env["LOCALAPPDATA"] = str(self.state_home)
        env["PYTHONUTF8"] = "1"
        if env_override:
            env.update(env_override)
        cmd = [sys.executable, str(SCRIPT_PATH), "--workspace", str(workspace or self.workspace), *args]
        return subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
        )

    def db_path(self):
        return self.state_home / "agent-scratch" / "registry.sqlite3"

    def init_git_repo(self, path=None):
        target = path or self.workspace
        subprocess.run(["git", "init", "-q"], cwd=target, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=target, check=True)
        subprocess.run(["git", "config", "user.name", "Test User"], cwd=target, check=True)

    def test_register_status_preview_clean_lifecycle(self):
        scratch = self.workspace / ".scratch" / "checkout-mobile"
        scratch.mkdir(parents=True)
        preview = scratch / "preview.html"
        preview.write_text("<h1>preview</h1>", encoding="utf-8")

        res = self.run_cli("register", "--", ".scratch/checkout-mobile/preview.html")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Registered 1 file(s)", res.stdout)

        status_res = self.run_cli("status", "--json")
        self.assertEqual(status_res.returncode, 0, status_res.stderr)
        status_data = json.loads(status_res.stdout)
        self.assertEqual(status_data["total_registered"], 1)
        self.assertEqual(status_data["groups"][0]["entries"][0]["state"], "eligible")

        preview_res = self.run_cli("clean", "--preview", "--json")
        self.assertEqual(preview_res.returncode, 0, preview_res.stderr)
        preview_data = json.loads(preview_res.stdout)
        self.assertTrue(preview_data["preview"])
        self.assertEqual(preview_data["counts"]["eligible"], 1)
        self.assertTrue(preview.exists())

        dry_run_res = self.run_cli("clean", "--dry-run", "--json")
        self.assertEqual(dry_run_res.returncode, 0, dry_run_res.stderr)
        dry_run_data = json.loads(dry_run_res.stdout)
        self.assertTrue(dry_run_data["preview"])
        self.assertEqual(dry_run_data["counts"]["eligible"], 1)
        self.assertTrue(preview.exists())

        clean_res = self.run_cli("clean", "--json")
        self.assertEqual(clean_res.returncode, 0, clean_res.stderr)
        clean_data = json.loads(clean_res.stdout)
        self.assertEqual(clean_data["counts"]["removed"], 1)
        self.assertFalse(preview.exists())

        after_status = self.run_cli("status")
        self.assertEqual(after_status.returncode, 0)
        self.assertEqual(after_status.stdout.strip(), "0 registered files")

    def test_modified_file_is_kept(self):
        f = self.workspace / "debug.py"
        f.write_text("print(1)\n", encoding="utf-8")
        self.assertEqual(self.run_cli("register", "--", "debug.py").returncode, 0)

        f.write_text("print(2)\n", encoding="utf-8")

        status_data = json.loads(self.run_cli("status", "--json").stdout)
        self.assertEqual(status_data["groups"][0]["entries"][0]["state"], "modified")

        clean_data = json.loads(self.run_cli("clean", "--json").stdout)
        self.assertEqual(clean_data["counts"]["kept"], 1)
        self.assertEqual(clean_data["counts"]["removed"], 0)
        self.assertTrue(f.exists())

    def test_git_tracked_file_rejected_and_protected(self):
        self.init_git_repo()
        tracked = self.workspace / "app.py"
        tracked.write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "app.py"], cwd=self.workspace, check=True)

        reg_tracked = self.run_cli("register", "--", "app.py")
        self.assertNotEqual(reg_tracked.returncode, 0)
        self.assertIn("tracked by Git", reg_tracked.stderr)

        # Register an untracked file, then stage it in Git before clean
        untracked = self.workspace / "repro.py"
        untracked.write_text("print('repro')\n", encoding="utf-8")
        self.assertEqual(self.run_cli("register", "--", "repro.py").returncode, 0)

        subprocess.run(["git", "add", "repro.py"], cwd=self.workspace, check=True)

        status_data = json.loads(self.run_cli("status", "--json").stdout)
        self.assertEqual(status_data["groups"][0]["entries"][0]["state"], "tracked")

        clean_data = json.loads(self.run_cli("clean", "--json").stdout)
        self.assertEqual(clean_data["counts"]["kept"], 1)
        self.assertEqual(clean_data["counts"]["removed"], 0)
        self.assertTrue(untracked.exists())

    def test_unregister_and_prune_missing(self):
        keep_me = self.workspace / "before.png"
        keep_me.write_bytes(b"png")
        gone = self.workspace / "after.png"
        gone.write_bytes(b"png2")

        self.assertEqual(self.run_cli("register", "--", "before.png", "after.png").returncode, 0)

        # Unregister keep_me: file remains on disk, removed from registry
        unreg = self.run_cli("unregister", "--json", "--", "before.png", "nonexistent.png")
        self.assertEqual(unreg.returncode, 0, unreg.stderr)
        unreg_data = json.loads(unreg.stdout)
        self.assertEqual(unreg_data["unregistered"], ["before.png"])
        self.assertEqual(unreg_data["not_found"], ["nonexistent.png"])
        self.assertTrue(keep_me.exists())

        # Delete gone from disk, preview should print MISSING, then unregister --missing prunes it
        gone.unlink()
        preview = self.run_cli("clean", "--preview")
        self.assertEqual(preview.returncode, 0)
        self.assertIn("MISSING after.png", preview.stdout)

        pruned = self.run_cli("unregister", "--missing", "--json")
        self.assertEqual(pruned.returncode, 0, pruned.stderr)
        pruned_data = json.loads(pruned.stdout)
        self.assertEqual(pruned_data["missing_pruned"], ["after.png"])
        self.assertEqual(self.run_cli("status").stdout.strip(), "0 registered files")

    def test_security_rejects_traversal_git_and_symlinks(self):
        outside = self.base / "outside.txt"
        outside.write_text("secret", encoding="utf-8")

        self.assertNotEqual(self.run_cli("register", "--", "../outside.txt").returncode, 0)
        self.assertNotEqual(self.run_cli("register", "--", str(outside)).returncode, 0)

        git_dir = self.workspace / ".git"
        git_dir.mkdir()
        (git_dir / "config").write_text("", encoding="utf-8")
        self.assertNotEqual(self.run_cli("register", "--", ".git/config").returncode, 0)

        if hasattr(os, "symlink"):
            link = self.workspace / "link.txt"
            try:
                link.symlink_to(outside)
            except OSError:
                self.skipTest("symlink creation not permitted in this environment")
            res = self.run_cli("register", "--", "link.txt")
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("link or reparse point", res.stderr)

    def test_scan_does_not_leak_workspace_root_name(self):
        # Workspace named "test" should still flag root-level repro.py
        test_ws = self.base / "test"
        test_ws.mkdir()
        (test_ws / "repro.py").write_text("x=1\n", encoding="utf-8")
        res_test = self.run_cli("scan", "--json", workspace=test_ws)
        self.assertEqual(res_test.returncode, 0, res_test.stderr)
        paths_test = [c["path"] for c in json.loads(res_test.stdout)["candidates"]]
        self.assertIn("repro.py", paths_test)

        # Workspace named "screenshots" should NOT falsely flag ordinary logo.png
        shots_ws = self.base / "screenshots"
        shots_ws.mkdir()
        (shots_ws / "logo.png").write_bytes(b"img")
        res_shots = self.run_cli("scan", "--json", workspace=shots_ws)
        self.assertEqual(res_shots.returncode, 0, res_shots.stderr)
        paths_shots = [c["path"] for c in json.loads(res_shots.stdout)["candidates"]]
        self.assertEqual(paths_shots, [])

    def test_scan_skips_heavy_build_dirs(self):
        dist = self.workspace / "dist"
        dist.mkdir()
        (dist / "preview.html").write_text("<html></html>", encoding="utf-8")
        scratch = self.workspace / ".scratch" / "t1"
        scratch.mkdir(parents=True)
        (scratch / "note.txt").write_text("hi", encoding="utf-8")

        res = self.run_cli("scan", "--summary", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["total_candidates"], 1)
        self.assertEqual(data["groups"][0]["examples"][0]["path"], str(Path(".scratch/t1/note.txt")))

    def test_empty_db_file_does_not_crash_readonly_commands(self):
        db = self.db_path()
        db.parent.mkdir(parents=True, exist_ok=True)
        db.touch()

        status_res = self.run_cli("status")
        self.assertEqual(status_res.returncode, 0, status_res.stderr)
        self.assertEqual(status_res.stdout.strip(), "0 registered files")

        preview_res = self.run_cli("clean", "--preview")
        self.assertEqual(preview_res.returncode, 0, preview_res.stderr)
        self.assertEqual(preview_res.stdout.strip(), "0 registered files")

    def test_legacy_four_column_db_backward_compatibility(self):
        f = self.workspace / "legacy.txt"
        f.write_text("hello", encoding="utf-8")
        stamp, digest = artifacts.hash_file(f)

        db = self.db_path()
        db.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute(
                "CREATE TABLE files (workspace TEXT, name TEXT, stamp TEXT, digest TEXT, PRIMARY KEY(workspace, name))"
            )
            conn.execute(
                "INSERT INTO files VALUES (?, ?, ?, ?)",
                (os.path.normcase(str(self.workspace)), "legacy.txt", stamp, digest),
            )

        # Read-only status works on legacy 4-column schema without modifying DB
        status_data = json.loads(self.run_cli("status", "--json").stdout)
        self.assertEqual(status_data["total_registered"], 1)
        self.assertEqual(status_data["groups"][0]["entries"][0]["state"], "eligible")

        # Clean migrates schema and removes the eligible file
        clean_data = json.loads(self.run_cli("clean", "--json").stdout)
        self.assertEqual(clean_data["counts"]["removed"], 1)
        self.assertFalse(f.exists())

    def test_reparse_point_helper_allows_cloud_tags_rejects_links(self):
        class FakeStat:
            def __init__(self, mode, attrs=0, tag=0):
                self.st_mode = mode
                self.st_file_attributes = attrs
                self.st_reparse_tag = tag

        regular_mode = 0o100644
        # OneDrive Files On-Demand cloud tag (0x9000001A) should be allowed
        cloud = FakeStat(regular_mode, artifacts.FILE_ATTRIBUTE_REPARSE_POINT, 0x9000001A)
        self.assertFalse(artifacts.is_link_or_junction(cloud))

        # Symlink & mount point reparse tags must be rejected
        symlink_rp = FakeStat(regular_mode, artifacts.FILE_ATTRIBUTE_REPARSE_POINT, artifacts.IO_REPARSE_TAG_SYMLINK)
        junction_rp = FakeStat(
            regular_mode, artifacts.FILE_ATTRIBUTE_REPARSE_POINT, artifacts.IO_REPARSE_TAG_MOUNT_POINT
        )
        unknown_rp = FakeStat(regular_mode, artifacts.FILE_ATTRIBUTE_REPARSE_POINT, 0)
        self.assertTrue(artifacts.is_link_or_junction(symlink_rp))
        self.assertTrue(artifacts.is_link_or_junction(junction_rp))
        self.assertTrue(artifacts.is_link_or_junction(unknown_rp))

    def test_batch_git_tracked_uses_single_subprocess_per_repo(self):
        self.init_git_repo()
        files = []
        for i in range(5):
            p = self.workspace / f"file_{i}.txt"
            p.write_text(f"content {i}", encoding="utf-8")
            files.append(p)
        subprocess.run(["git", "add", "file_0.txt", "file_2.txt"], cwd=self.workspace, check=True)

        real_run = subprocess.run
        with mock.patch("artifacts.subprocess.run", wraps=real_run) as mocked_run:
            tracked, errors = artifacts.batch_git_tracked(files)
            self.assertEqual(mocked_run.call_count, 1)
        self.assertEqual(errors, {})
        self.assertEqual(tracked, {files[0], files[2]})


    def test_task_metadata_filter_in_status_and_clean(self):
        a = self.workspace / ".scratch" / "opt-a" / "bench.py"
        b = self.workspace / ".scratch" / "opt-b" / "repro.py"
        a.parent.mkdir(parents=True)
        b.parent.mkdir(parents=True)
        a.write_text("a", encoding="utf-8")
        b.write_text("b", encoding="utf-8")

        self.assertEqual(self.run_cli("register", "--task", "opt-a", "--", ".scratch/opt-a/bench.py").returncode, 0)
        self.assertEqual(self.run_cli("register", "--task", "opt-b", "--", ".scratch/opt-b/repro.py").returncode, 0)

        st_a = json.loads(self.run_cli("status", "--task", "opt-a", "--json").stdout)
        self.assertEqual(st_a["total_registered"], 1)
        self.assertEqual(st_a["groups"][0]["entries"][0]["task"], "opt-a")

        cl_a = json.loads(self.run_cli("clean", "--task", "opt-a", "--json").stdout)
        self.assertEqual(cl_a["counts"]["removed"], 1)
        self.assertFalse(a.exists())
        self.assertTrue(b.exists())

    def test_clean_older_than_and_fail_closed_on_legacy_null_timestamp(self):
        old_file = self.workspace / "old.txt"
        new_file = self.workspace / "new.txt"
        legacy_file = self.workspace / "legacy_no_ts.txt"
        old_file.write_text("old", encoding="utf-8")
        new_file.write_text("new", encoding="utf-8")
        legacy_file.write_text("legacy", encoding="utf-8")

        self.assertEqual(self.run_cli("register", "--", "old.txt", "new.txt", "legacy_no_ts.txt").returncode, 0)

        # Backdate old.txt by 10 days, null out legacy_no_ts.txt timestamp
        with closing(sqlite3.connect(self.db_path())) as conn, conn:
            conn.execute("UPDATE files SET registered_at = registered_at - ? WHERE name = ?", (10 * 86400, "old.txt"))
            conn.execute("UPDATE files SET registered_at = NULL WHERE name = ?", ("legacy_no_ts.txt",))

        res = self.run_cli("clean", "--older-than", "7d", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["counts"]["removed"], 1)
        self.assertFalse(old_file.exists())
        self.assertTrue(new_file.exists())
        self.assertTrue(legacy_file.exists())

    def test_clean_prune_empty_dirs_strictly_inside_scratch(self):
        nested = self.workspace / ".scratch" / "task1" / "sub" / "preview.html"
        nested.parent.mkdir(parents=True)
        nested.write_text("<h1>ok</h1>", encoding="utf-8")

        outside_scratch = self.workspace / "custom_dir" / "repro.py"
        outside_scratch.parent.mkdir()
        outside_scratch.write_text("x=1", encoding="utf-8")

        self.assertEqual(
            self.run_cli("register", "--", ".scratch/task1/sub/preview.html", "custom_dir/repro.py").returncode, 0
        )

        res = self.run_cli("clean", "--prune-empty-dirs", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertEqual(data["counts"]["removed"], 2)
        self.assertFalse(nested.exists())
        self.assertFalse((self.workspace / ".scratch" / "task1" / "sub").exists())
        self.assertFalse((self.workspace / ".scratch" / "task1").exists())
        # Non-scratch directory must NEVER be pruned even if empty
        self.assertTrue((self.workspace / "custom_dir").exists())
        self.assertGreaterEqual(len(data["pruned_dirs"]), 2)

    def test_scan_annotates_tracked_and_registered_and_filters_untracked(self):
        self.init_git_repo()
        tracked_shot = self.workspace / "before.png"
        untracked_shot = self.workspace / "after.png"
        tracked_shot.write_bytes(b"1")
        untracked_shot.write_bytes(b"2")
        subprocess.run(["git", "add", "before.png"], cwd=self.workspace, check=True)
        self.assertEqual(self.run_cli("register", "--", "after.png").returncode, 0)

        res_all = self.run_cli("scan", "--json")
        self.assertEqual(res_all.returncode, 0, res_all.stderr)
        by_path = {c["path"]: c for c in json.loads(res_all.stdout)["candidates"]}
        self.assertTrue(by_path["before.png"]["tracked"])
        self.assertFalse(by_path["before.png"]["registered"])
        self.assertFalse(by_path["after.png"]["tracked"])
        self.assertTrue(by_path["after.png"]["registered"])

        res_untracked = self.run_cli("scan", "--untracked-only", "--json")
        self.assertEqual(res_untracked.returncode, 0, res_untracked.stderr)
        paths = [c["path"] for c in json.loads(res_untracked.stdout)["candidates"]]
        self.assertEqual(paths, ["after.png"])

    def test_parse_duration_seconds_validation(self):
        self.assertEqual(artifacts.parse_duration_seconds("7d"), 7 * 86400)
        self.assertEqual(artifacts.parse_duration_seconds("12h"), 12 * 3600)
        self.assertEqual(artifacts.parse_duration_seconds("30m"), 30 * 60)
        self.assertEqual(artifacts.parse_duration_seconds("45s"), 45)
        for bad in ["", "0d", "-1d", "7w", "abc"]:
            with self.assertRaises(ValueError):
                artifacts.parse_duration_seconds(bad)

    def test_unicode_and_spaces_in_filenames_with_git(self):
        self.init_git_repo()
        task_dir = self.workspace / ".scratch" / "优化任务 1"
        task_dir.mkdir(parents=True)
        tracked = task_dir / "保留 对比图.png"
        disposable = task_dir / "临时 预览.html"
        tracked.write_bytes(b"keep")
        disposable.write_text("<h1>tmp</h1>", encoding="utf-8")
        subprocess.run(["git", "add", tracked.relative_to(self.workspace).as_posix()], cwd=self.workspace, check=True)

        self.assertNotEqual(self.run_cli("register", "--", str(tracked.relative_to(self.workspace))).returncode, 0)
        self.assertEqual(self.run_cli("register", "--", str(disposable.relative_to(self.workspace))).returncode, 0)

        scan_data = json.loads(self.run_cli("scan", "--untracked-only", "--json").stdout)
        self.assertEqual([c["path"] for c in scan_data["candidates"]], [str(disposable.relative_to(self.workspace))])

        clean_data = json.loads(self.run_cli("clean", "--json").stdout)
        self.assertEqual(clean_data["counts"]["removed"], 1)
        self.assertTrue(tracked.exists())
        self.assertFalse(disposable.exists())

    def test_scan_untracked_only_fails_closed_when_git_errors(self):
        self.init_git_repo()
        f = self.workspace / "repro.py"
        f.write_text("x=1", encoding="utf-8")
        with mock.patch("artifacts.batch_git_tracked", return_value=(set(), {f: artifacts.GitCheckError("git broken")})):
            import io
            from contextlib import redirect_stdout

            buf = io.StringIO()
            with redirect_stdout(buf):
                artifacts.scan(
                    self.workspace,
                    self.db_path(),
                    os.path.normcase(str(self.workspace)),
                    untracked_only=True,
                    as_json=True,
                )
            data = json.loads(buf.getvalue())
            self.assertEqual(data["candidates"], [])
            self.assertTrue(any("git broken" in err for err in data["errors"]))

    def test_workspace_config_skip_dirs_and_extra_patterns(self):
        (self.workspace / ".agent-scratch.json").write_text(
            json.dumps({"skip_dirs": ["datasets"], "extra_patterns": ["*.bak", "tmp_*.py"]}),
            encoding="utf-8",
        )
        ds = self.workspace / "datasets"
        ds.mkdir()
        (ds / "before.png").write_bytes(b"img")
        (self.workspace / "notes.bak").write_text("old", encoding="utf-8")
        (self.workspace / "tmp_check.py").write_text("x=1", encoding="utf-8")

        res = self.run_cli("scan", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        paths = sorted(c["path"] for c in json.loads(res.stdout)["candidates"])
        self.assertEqual(paths, ["notes.bak", "tmp_check.py"])

    def test_clean_preview_reports_prunable_empty_scratch_dirs(self):
        f = self.workspace / ".scratch" / "task2" / "sub" / "preview.html"
        f.parent.mkdir(parents=True)
        f.write_text("hi", encoding="utf-8")
        self.assertEqual(self.run_cli("register", "--", ".scratch/task2/sub/preview.html").returncode, 0)

        res = self.run_cli("clean", "--preview", "--prune-empty-dirs", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        data = json.loads(res.stdout)
        self.assertTrue(f.exists())
        self.assertIn(str(Path(".scratch/task2/sub")), data["pruned_dirs"])
        self.assertIn(str(Path(".scratch/task2")), data["pruned_dirs"])

    def test_register_and_unregister_deduplicate_equivalent_paths(self):
        f = self.workspace / "repro.py"
        f.write_text("x=1\n", encoding="utf-8")

        reg = self.run_cli("register", "--json", "--", "repro.py", "./repro.py")
        self.assertEqual(reg.returncode, 0, reg.stderr)
        reg_data = json.loads(reg.stdout)
        self.assertEqual(reg_data["count"], 1)
        self.assertEqual(reg_data["registered"], ["repro.py"])

        unreg = self.run_cli("unregister", "--json", "--", "repro.py", "./repro.py")
        self.assertEqual(unreg.returncode, 0, unreg.stderr)
        unreg_data = json.loads(unreg.stdout)
        self.assertEqual(unreg_data["counts"]["unregistered"], 1)
        self.assertEqual(unreg_data["counts"]["not_found"], 0)

if __name__ == "__main__":
    unittest.main()
