"""PreToolUse hook: block `git commit` when the changes contain secrets.

Checks file names (.env) and added lines for DB URLs with real passwords, JWTs (Supabase keys),
Supabase/Anthropic/GitHub tokens and cookie values. Exit 2 blocks the tool call and shows the
reason to Claude.

The hook runs before the command, so what `git add ... && git commit`, `commit -a` or
`commit <path>` will take in is not staged yet: every change in the working tree is checked, new
files included. If the check itself fails, the commit is blocked too.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

PATTERNS = {
    "Postgres URL with password": re.compile(r"postgres(?:ql)?://[^:\s/]+:(?!<password>)[^@\s]+@"),
    "JWT / Supabase key": re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]+"),
    "Supabase access token": re.compile(r"\bsbp_[A-Za-z0-9]{20,}"),
    "Anthropic/OpenAI-style key": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    "GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    "Cookie value": re.compile(r"(?i)\b(?:cookie|set-cookie|RPL_COOKIE)\b\s*[=:]\s*['\"]?[^\s'\"]{20,}"),
}
ALLOWED_ENV_FILES = {".env.example"}


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], check=True, cwd=ROOT, capture_output=True,
        encoding="utf-8", errors="replace",
    ).stdout


def find_problems(command: str) -> list[str]:
    problems = []
    # Only where a command can start: a commit message may mention it.
    if re.search(r"(?m)(?:^|[;&|(])[ \t]*git(?:\s+-C\s+\S+)?\s+add\b[^;|&\n]*\s(?:-[a-zA-Z]*f[a-zA-Z]*|--force)\b",
                 command):
        problems.append("`git add --force` can take in ignored files: run it as a separate command first")

    names: list[str] = []
    diff = ""
    for scope in (["--cached"], []):
        names += git("diff", *scope, "--name-only").splitlines()
        diff += git("diff", *scope, "-U0", "--text")
    for name in filter(None, git("ls-files", "--others", "--exclude-standard", "-z").split("\0")):
        names.append(name)
        if (ROOT / name).is_file():  # not for a nested repo: git records only its commit id
            text = (ROOT / name).read_text(encoding="utf-8", errors="replace")
            diff += f"\n+++ b/{name}\n" + "".join(f"+{line}\n" for line in text.splitlines())

    for name in names:
        base = Path(name).name
        if base.startswith(".env") and base not in ALLOWED_ENV_FILES:
            problems.append(f"{name}: env file must not be committed")

    current = "?"
    for line in diff.splitlines():
        if line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else line[4:]
            continue
        if not line.startswith("+") or line.startswith("+++"):
            continue
        for label, rx in PATTERNS.items():
            if rx.search(line.replace("\0", "")):  # UTF-16 text (PowerShell) is ASCII with NULs between
                problems.append(f"{current}: {label}")
    return problems


def main() -> int:
    event = json.loads(sys.stdin.buffer.read().decode("utf-8-sig") or "{}")
    command = (event.get("tool_input") or {}).get("command", "")
    if not re.search(r"\bgit\b[^;|&]*\bcommit\b", command):
        return 0

    try:
        problems = find_problems(command)
    except Exception as e:  # noqa: BLE001  an unchecked commit must not pass
        problems = [f"the check itself failed: {type(e).__name__}: {e}"]

    if problems:
        sys.stderr.write(
            "Commit blocked: possible secrets in the changes:\n  "
            + "\n  ".join(sorted(set(problems)))
            + "\nMove the value to .env / CI secrets, unstage it, then commit again. "
            "If it is a false positive, tell the user and let them decide.\n"
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
