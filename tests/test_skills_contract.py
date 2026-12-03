"""Contract tests keeping skills, agent metadata, docs, and CLI flags in sync."""
import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import artifacts  # noqa: E402


def parse_frontmatter(text):
    match = re.match(r"^---\n(.*?)\n---\n", text, re.DOTALL)
    if not match:
        return None
    data = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            data[key.strip()] = value.strip().strip('"').strip("'")
    return data


def collect_cli_flags():
    parser = artifacts.build_parser()
    flags = set()
    for action in parser._actions:
        flags.update(action.option_strings)
        if getattr(action, "choices", None) and isinstance(action.choices, dict):
            for subparser in action.choices.values():
                for sub_action in subparser._actions:
                    flags.update(sub_action.option_strings)
    return flags


class SkillsContractTestCase(unittest.TestCase):
    def test_all_skills_have_valid_frontmatter(self):
        expected = {
            REPO_ROOT / "SKILL.md": "agent-scratch",
            REPO_ROOT / "skills" / "agent-clean" / "SKILL.md": "agent-clean",
            REPO_ROOT / "skills" / "agent-scan" / "SKILL.md": "agent-scan",
            REPO_ROOT / "skills" / "agent-status" / "SKILL.md": "agent-status",
        }
        for path, expected_name in expected.items():
            self.assertTrue(path.exists(), f"missing skill file: {path}")
            fm = parse_frontmatter(path.read_text(encoding="utf-8"))
            self.assertIsNotNone(fm, f"missing YAML frontmatter in {path}")
            self.assertEqual(fm.get("name"), expected_name)
            self.assertTrue(fm.get("description"), f"empty description in {path}")

    def test_agent_clean_blocks_implicit_invocation_across_harnesses(self):
        clean_skill = REPO_ROOT / "skills" / "agent-clean" / "SKILL.md"
        fm = parse_frontmatter(clean_skill.read_text(encoding="utf-8"))
        self.assertEqual(fm.get("disable-model-invocation"), "true")

        codex_meta = REPO_ROOT / "skills" / "agent-clean" / "agents" / "openai.yaml"
        self.assertTrue(codex_meta.exists(), "missing Codex agents/openai.yaml for agent-clean")
        yaml_text = codex_meta.read_text(encoding="utf-8")
        self.assertIn("allow_implicit_invocation: false", yaml_text)

    def test_no_stale_project_or_state_names(self):
        stale = ("agent-artifact-manager", "artifact-hygiene")
        files_to_check = [
            REPO_ROOT / "README.md",
            REPO_ROOT / "SKILL.md",
            REPO_ROOT / "scripts" / "artifacts.py",
            REPO_ROOT / "skills" / "agent-clean" / "SKILL.md",
            REPO_ROOT / "skills" / "agent-scan" / "SKILL.md",
            REPO_ROOT / "skills" / "agent-status" / "SKILL.md",
        ]
        for path in files_to_check:
            content = path.read_text(encoding="utf-8")
            for term in stale:
                self.assertNotIn(term, content, f"stale reference {term!r} found in {path}")

    def test_documented_flags_exist_in_cli_parser(self):
        known_flags = collect_cli_flags()
        skill_files = [
            REPO_ROOT / "SKILL.md",
            REPO_ROOT / "skills" / "agent-clean" / "SKILL.md",
            REPO_ROOT / "skills" / "agent-scan" / "SKILL.md",
            REPO_ROOT / "skills" / "agent-status" / "SKILL.md",
        ]
        for path in skill_files:
            content = path.read_text(encoding="utf-8")
            for flag in re.findall(r"`(--[a-z][a-z0-9-]*)`", content):
                self.assertIn(flag, known_flags, f"documented flag {flag} in {path} missing from CLI")


if __name__ == "__main__":
    unittest.main()
