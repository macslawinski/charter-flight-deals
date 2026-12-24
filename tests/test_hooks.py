"""The pre-commit hook that keeps secrets out of the repo, tested with real commits."""

import shutil
import subprocess
from pathlib import Path

import pytest

HOOKS = Path(__file__).parents[1] / ".githooks"
SECRET = 'url = "postgresql://postgres:' + 'Zażółć123@db.example.com/postgres"\n'  # split: not a match here


@pytest.fixture
def repo(tmp_path):
    shutil.copytree(HOOKS, tmp_path / ".githooks", ignore=shutil.ignore_patterns("__pycache__"))
    git(tmp_path, "init", "-q")
    for key, value in {"core.hooksPath": ".githooks", "user.name": "t", "user.email": "t@example.com",
                       "commit.gpgsign": "false", "core.autocrlf": "false"}.items():
        git(tmp_path, "config", key, value)
    (tmp_path / ".gitignore").write_text(".env\n")
    (tmp_path / "a.py").write_text("x = 1\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-m", "clean first commit")
    return tmp_path


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def blocked(repo: Path, *args: str) -> bool:
    result = subprocess.run(["git", "commit", "-m", "x", *args], cwd=repo, capture_output=True, check=False)
    assert result.returncode == 0 or b"Commit blocked" in result.stderr, result.stderr
    return result.returncode != 0


@pytest.mark.parametrize("args", [["-a"], ["a.py"]])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-16"])  # PowerShell redirects can write UTF-16
def test_secret_in_a_tracked_file(repo, args, encoding):
    (repo / "a.py").write_text(SECRET, encoding=encoding)
    assert blocked(repo, *args)


@pytest.mark.parametrize("before", ["", "++ ", "x\f", "x\r", "@@ ", "diff --git \n"])
def test_secret_in_a_new_file_whatever_precedes_it(repo, before):
    (repo / "b.txt").write_text(before + SECRET, encoding="utf-8", newline="")
    git(repo, "add", "b.txt")
    assert blocked(repo)


def test_env_file_forced_in(repo):
    (repo / ".env").write_text("A=1\n")
    git(repo, "add", "-f", ".env")
    assert blocked(repo)


def test_only_what_is_committed_counts(repo):
    (repo / "notes.txt").write_text(SECRET, encoding="utf-8")  # untracked, stays out
    (repo / "a.py").write_text("x = 2\n")
    assert not blocked(repo, "-a", "-m", "Mentions `git add -f .env`")


def test_removing_a_secret_is_allowed(repo):
    (repo / "a.py").write_text(SECRET, encoding="utf-8")
    git(repo, "commit", "--no-verify", "-am", "an old mistake")
    (repo / "a.py").write_text("x = 1\n")
    assert not blocked(repo, "-a")


def test_error_in_the_hook_blocks(repo):
    (repo / ".githooks" / "block_secrets.py").write_text("raise SystemError\n")
    (repo / "a.py").write_text("x = 2\n")
    result = subprocess.run(["git", "commit", "-am", "x"], cwd=repo, capture_output=True, check=False)
    assert result.returncode != 0
