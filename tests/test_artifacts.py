"""Unit and integration tests for scripts/artifacts.py (stdlib only)."""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT_PATH = REPO_ROOT / "scripts" / "artifacts.py"
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import artifacts  # noqa: E402


class ArtifactsTestCase(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.base = Path(self.tempdir.name).resolve()
        self.workspace = self.base / "project"
        self.workspace.mkdir()
        self.state_home = self.base / "state_home"
        self.state_home.mkdir()

    def tearDown(self):
        self.tempdir.cleanup()

    def run_cli(self, *args, workspace=None, env_override=None):
        env = os.environ.copy()
        env["HOME"] = str(self.state_home)
        env["LOCALAPPDATA"] = str(self.state_home)
        if env_override:
            env.update(env_override)
        cmd = [sys.executable, str(SCRIPT_PATH), "--workspace", str(workspace or self.workspace), *args]
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)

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


if __name__ == "__main__":
    unittest.main()
