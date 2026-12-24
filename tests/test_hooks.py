"""The Claude Code hook that keeps secrets out of commits, run the way Claude Code runs it."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).parents[1] / ".claude" / "hooks" / "block_secrets.py"
SECRET = 'url = "postgresql://postgres:' + 'Zażółć123@db.example.com/postgres"\n'  # split: not a match here


@pytest.fixture
def repo(tmp_path):
    (tmp_path / ".claude" / "hooks").mkdir(parents=True)
    shutil.copy(HOOK, tmp_path / ".claude" / "hooks")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text(".env\n.claude/\n")
    return tmp_path


def run(repo: Path, command: str) -> int:
    event = json.dumps({"tool_input": {"command": command}})
    return subprocess.run([sys.executable, repo / ".claude" / "hooks" / HOOK.name], input=event,
                          text=True, capture_output=True, check=False).returncode


def test_secret_added_and_committed_in_one_command(repo):
    (repo / "a.py").write_text(SECRET, encoding="utf-8")
    assert run(repo, "git add a.py && git commit -m x") == 2
    subprocess.run(["git", "add", "a.py"], cwd=repo, check=True)
    assert run(repo, "git commit -m x") == 2


def test_clean_commit_and_other_commands_pass(repo):
    (repo / "a.py").write_text("x = 1\n")
    (repo / ".env").write_text(SECRET, encoding="utf-8")  # ignored by git, never committed
    assert run(repo, "git add -A && git commit -m x") == 0
    (repo / "b.py").write_text(SECRET, encoding="utf-8")
    assert run(repo, "git status") == 0
