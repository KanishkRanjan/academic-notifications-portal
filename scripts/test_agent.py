"""Tests for scripts/agent: task front matter and the lane check. Run: python3 -m unittest scripts/test_agent.py"""

from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import textwrap
import unittest

SCRIPT = Path(__file__).resolve().parent / "agent"
_loader = SourceFileLoader("agent", str(SCRIPT))
agent = module_from_spec(spec_from_loader("agent", _loader))
_loader.exec_module(agent)

HEADER = "id: T-009\ntitle: Example\nlane: forms\nstatus: ready\n"


def task(front: str) -> str:
    return f"---\n{front}---\n\n## Goal\n"


class ParseTaskTests(unittest.TestCase):
    def test_inline_and_multi_line_lists_read_the_same(self):
        inline = agent.parse_task(
            task(HEADER + "depends_on: [T-001]\ntouches: [a.py, 'b/c.py']\n"), "T-009.md"
        )
        listed = agent.parse_task(
            task(HEADER + 'depends_on:\n  - T-001\ntouches:\n  - a.py\n  - "b/c.py"\n'), "T-009.md"
        )
        self.assertEqual(inline["touches"], ["a.py", "b/c.py"])
        self.assertEqual(listed["touches"], inline["touches"])
        self.assertEqual(listed["depends_on"], ["T-001"])

    def test_missing_and_empty_inline_lists_default_to_empty(self):
        self.assertEqual(agent.parse_task(task(HEADER), "T-009.md")["touches"], [])
        self.assertEqual(agent.parse_task(task(HEADER + "touches: []\n"), "T-009.md")["touches"], [])

    def test_malformed_front_matter_names_the_file_and_line(self):
        cases = {
            "touches:\n": "touches has no items",
            "touches: a.py\n": "touches must be a list",
            "  - stray.py\n": "list item outside a list key",
            "status: ready\n": "status appears twice",
            "just words\n": "cannot read this front matter line",
            "  title: indented\n": "cannot read this front matter line",
            "touches:\n  -\n": "empty list item",
        }
        for extra, message in cases.items():
            with self.subTest(extra=extra), self.assertRaises(SystemExit) as raised:
                agent.parse_task(task(HEADER + extra), "T-009.md")
            self.assertIn("T-009.md:", str(raised.exception))
            self.assertIn(message, str(raised.exception))

    def test_every_task_on_this_checkout_parses(self):
        self.assertTrue(agent.load_tasks(None))


class CheckTests(unittest.TestCase):
    """Runs the real script in a throwaway repository, so git behaves exactly as on a worktree."""

    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo)
        (self.repo / "scripts").mkdir()
        shutil.copy(SCRIPT, self.repo / "scripts/agent")
        (self.repo / "agents/tasks").mkdir(parents=True)
        (self.repo / "agents/lanes.toml").write_text(
            textwrap.dedent(
                """
                [lanes.forms]
                slot = 1
                owns = ["forms/**"]
                [lanes.other]
                slot = 2
                owns = ["other/**"]
                [shared]
                paths = ["shared.py", "scripts/**", "agents/lanes.toml", "backend/portal/migrations/**"]
                """
            )
        )
        (self.repo / "agents/tasks/T-009.md").write_text(task(HEADER + "touches:\n  - other/allowed.py\n"))
        for path in (
            "forms/a.py",
            "other/allowed.py",
            "other/b.py",
            "shared.py",
            "backend/portal/migrations/0001_initial.py",
        ):
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text("x = 1\n")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "base")
        self.git("checkout", "-q", "-b", "task/T-009")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.repo, check=True, capture_output=True)

    def check(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("GITHUB_", "GIT_"))}
        return subprocess.run(
            ["python3", "scripts/agent", "check", "--base", "main"],
            cwd=self.repo,
            env=env,
            text=True,
            capture_output=True,
        )

    def test_uncommitted_change_outside_the_lane_fails_before_commit(self):
        (self.repo / "other/b.py").write_text("x = 2\n")
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("other/b.py (owned by other)", result.stdout)

    def test_untracked_and_staged_files_are_checked(self):
        (self.repo / "other/new.py").write_text("x = 3\n")
        self.assertIn("other/new.py", self.check().stdout)
        (self.repo / "other/new.py").unlink()
        (self.repo / "other/staged.py").write_text("x = 4\n")
        self.git("add", "other/staged.py")
        self.assertIn("other/staged.py", self.check().stdout)

    def test_only_the_regenerated_initial_migration_is_allowed(self):
        (self.repo / "backend/portal/migrations/0001_initial.py").write_text("x = 7\n")
        self.assertEqual(self.check().returncode, 0)
        (self.repo / "backend/portal/migrations/0002_again.py").write_text("x = 6\n")
        result = self.check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(
            "0002_again.py: only backend/portal/migrations/0001_initial.py is allowed", result.stdout
        )

    def test_lane_files_multi_line_touches_and_shared_paths_pass(self):
        for path in ("forms/a.py", "other/allowed.py", "shared.py"):
            (self.repo / path).write_text("x = 5\n")
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("all changes are within lane forms", result.stdout)


if __name__ == "__main__":
    unittest.main()
