"""git pre-commit check: stop a commit that contains secrets. Any error in here stops it too.

Checks the index, i.e. exactly what is about to be committed: file names (.env) and added lines for
DB URLs with real passwords, JWTs (Supabase keys), Supabase/Anthropic/GitHub tokens and cookie values.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import PurePosixPath

PATTERNS = {
    "Postgres URL with password": re.compile(r"postgres(?:ql)?://[^:\s/]+:(?!<password>)[^@\s]+@"),
    "JWT / Supabase key": re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]+"),
    "Supabase access token": re.compile(r"\bsbp_[A-Za-z0-9]{20,}"),
    "Anthropic/OpenAI-style key": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    "GitHub token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    "Cookie value": re.compile(r"(?i)\b(?:cookie|set-cookie|RPL_COOKIE)\b\s*[=:]\s*['\"]?[^\s'\"]{20,}"),
}
ALLOWED_ENV_FILES = {".env.example"}


def staged(*args: str) -> bytes:
    # No cwd: git runs the hook at the top of the work tree and points GIT_INDEX_FILE at the right index
    # (a temporary one for `commit -a` and `commit <path>`).
    return subprocess.run(
        ["git", "diff", "--cached", "--no-renames", "--diff-filter=d", *args], check=True, stdout=subprocess.PIPE
    ).stdout


def find_problems() -> set[str]:
    problems = set()
    for raw in staged("--name-only", "-z").split(b"\0"):
        name = raw.decode("utf-8", "replace")
        base = PurePosixPath(name).name
        if base.startswith(".env") and base not in ALLOWED_ENV_FILES:
            problems.add(f"{name}: env file must not be committed")

    current, in_hunk = "?", False
    # Bytes split at \n only, the way git writes them. Inside a hunk every content line has a prefix, so
    # an unprefixed "diff --git" is always the next file.
    for line in staged("-U0", "--text", "--no-color", "--no-ext-diff", "--no-textconv").split(b"\n"):
        if line.startswith(b"diff --git "):
            in_hunk = False
        elif line.startswith(b"@@"):
            in_hunk = True
        elif not in_hunk:
            if line.startswith(b"+++ "):
                current = line[4:].decode("utf-8", "replace").removeprefix("b/")
        elif line.startswith(b"+"):
            # UTF-16 text (PowerShell redirects) is ASCII with NULs between
            text = line[1:].replace(b"\0", b"").decode("utf-8", "replace")
            problems |= {f"{current}: {label}" for label, rx in PATTERNS.items() if rx.search(text)}
    return problems


def main() -> int:
    problems = find_problems()
    if not problems:
        return 0
    sys.stderr.write(
        "Commit blocked: possible secrets in the staged changes:\n  "
        + "\n  ".join(sorted(problems)).encode("ascii", "replace").decode()
        + "\nMove the value to .env / CI secrets, unstage it, then commit again. "
        "Claude: if it is a false positive, tell the user and let them decide.\n"
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
