#!/usr/bin/env python3
"""Refresh public GitHub profile stats and push only if the cards changed."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKEN_ENV = "GITHUB_READ_TOKEN"
TARGETS = ["assets/profile/github-stats.svg", "assets/profile/top-languages.svg"]


def run(args: list[str], *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, cwd=ROOT, env=env, text=True, check=True)


def main() -> int:
    token = os.environ.get(TOKEN_ENV)
    if not token:
        print(f"Required secret {TOKEN_ENV} is not available.", file=sys.stderr)
        return 2

    # Fast-forward only so this scheduled job never overwrites unrelated local work.
    run(["git", "pull", "--ff-only", "origin", "main"])
    run([sys.executable, str(ROOT / "scripts" / "generate_profile_stats.py")])

    changed = subprocess.run(
        ["git", "diff", "--quiet", "--", *TARGETS], cwd=ROOT, check=False
    ).returncode
    if changed == 0:
        print("Public stats are unchanged; no commit or push needed.")
        return 0
    if changed != 1:
        print("Could not check the generated stats diff.", file=sys.stderr)
        return changed

    run(["git", "add", "--", *TARGETS])
    run(["git", "diff", "--cached", "--check"])
    run([
        "git", "-c", "user.name=Aditya",
        "-c", "user.email=adit.widi@gmail.com",
        "commit", "-m", "chore: refresh public GitHub profile stats",
    ])

    # The helper reads the secret from the environment, without placing its value in argv or logs.
    credential_helper = (
        "!f() { "
        'if [ \"$1\" = get ]; then '
        'printf \"username=x-access-token\\npassword=%s\\n\\n\" \"$GITHUB_READ_TOKEN\"; '
        "fi; "
        "}; f"
    )
    push_env = os.environ.copy()
    run(["git", "-c", f"credential.helper={credential_helper}", "push", "origin", "main"], env=push_env)
    print("Updated and pushed the public GitHub profile stats.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
