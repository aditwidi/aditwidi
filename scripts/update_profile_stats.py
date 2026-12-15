#!/usr/bin/env python3
"""Refresh aggregate GitHub profile stats and push only if cards changed."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKEN = os.environ.get("GITHUB_READ_TOKEN") or os.environ.get("github_read_token")
TARGETS = ["assets/profile/github-stats.svg", "assets/profile/top-languages.svg", "assets/profile/activity.svg"]


def run(args: list[str], *, env: dict[str, str] | None = None) -> None:
    subprocess.run(args, cwd=ROOT, env=env, text=True, check=True)


def main() -> int:
    if not TOKEN:
        print("The stored GitHub read token is not available to this scheduled run.", file=sys.stderr)
        return 2

    env = os.environ.copy()
    # Normalize the scheduled secret name for the generator and Git credential helper.
    env["GITHUB_READ_TOKEN"] = TOKEN

    run(["git", "pull", "--ff-only", "origin", "main"], env=env)
    run([sys.executable, str(ROOT / "scripts" / "generate_profile_stats.py")], env=env)

    credential_helper = (
        "!f() { if [ \"$1\" = get ]; then "
        'printf "username=x-access-token\\npassword=%s\\n\\n" "$GITHUB_READ_TOKEN"; '
        "fi; }; f"
    )
    def push_pending() -> None:
        run([
            "git", "-c", f"credential.helper={credential_helper}",
            "push", "origin", "main",
        ], env=env)

    changed = subprocess.run(["git", "diff", "--quiet", "--", *TARGETS], cwd=ROOT, env=env, check=False).returncode
    if changed == 0:
        ahead = subprocess.check_output(
            ["git", "rev-list", "--count", "origin/main..HEAD"], cwd=ROOT, env=env, text=True
        ).strip()
        if int(ahead):
            push_pending()
            print("Pushed pending profile commits; aggregate stats themselves were unchanged.")
        else:
            print("Aggregate stats are unchanged; no commit or push needed.")
        return 0
    if changed != 1:
        print("Could not check the generated stats diff.", file=sys.stderr)
        return changed

    run(["git", "add", "--", *TARGETS], env=env)
    run(["git", "diff", "--cached", "--check"], env=env)
    run([
        "git", "-c", "user.name=Aditya",
        "-c", "user.email=adit.widi@gmail.com",
        "commit", "-m", "chore: refresh aggregate GitHub profile stats",
    ], env=env)
    push_pending()
    print("Updated and pushed the aggregate GitHub stats cards.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
