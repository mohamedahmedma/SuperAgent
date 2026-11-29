#!/usr/bin/env python3
"""Decide whether a push to main can skip CI because its PR already passed it.

CI is skipped only when ALL of these hold for the merged pull request:
  * CI (ci.yml, pull_request event) succeeded on the PR's final head commit;
  * that head already contained the previous tip of main (the PR was up to date), so
    the tree CI tested is the tree being released;
  * the pushed commit's tree is identical to the PR head's tree.

Anything else - a direct push, a manual run, a PR that was behind main, failed or
missing checks, an API error - prints the reason and requires the full CI run.
Writes `verified=true|false` to $GITHUB_OUTPUT and a one-line reason to the summary.
"""

from __future__ import annotations

import os
import subprocess


def gh(path: str, jq: str) -> str:
    result = subprocess.run(["gh", "api", path, "--jq", jq], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def decide(repo: str, sha: str, before: str, event: str) -> tuple[bool, str]:
    if event != "push":
        return False, f"triggered by {event}, not a merge"
    pr = gh(
        f"repos/{repo}/commits/{sha}/pulls",
        '[.[] | select(.merged_at != null and .base.ref == "main")][0]'
        ' | "\\(.number) \\(.head.sha)"',
    )
    if not pr or pr == "null null":
        return False, "not merged from a pull request"
    number, head = pr.split()
    passed = gh(
        f"repos/{repo}/actions/workflows/ci.yml/runs?head_sha={head}&event=pull_request",
        '[.workflow_runs[] | select(.conclusion == "success")] | length',
    )
    if not passed.isdigit() or int(passed) == 0:
        return False, f"#{number} has no successful CI run on {head[:7]}"
    if gh(f"repos/{repo}/compare/{before}...{head}", ".status") not in ("ahead", "identical"):
        return False, f"#{number} was behind main when merged, so CI never tested this tree"
    tree = gh(f"repos/{repo}/git/commits/{sha}", ".tree.sha")
    if not tree or tree != gh(f"repos/{repo}/git/commits/{head}", ".tree.sha"):
        return False, f"the merged tree differs from #{number}'s tested head"
    return True, f"#{number} passed CI on exactly this tree"


def main() -> None:
    verified, reason = decide(
        os.environ["GITHUB_REPOSITORY"],
        os.environ["GITHUB_SHA"],
        os.environ.get("BEFORE", ""),
        os.environ["GITHUB_EVENT_NAME"],
    )
    print(("Skipping CI: " if verified else "Running CI: ") + reason)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        summary.write(f"**CI {'skipped' if verified else 'required'}**: {reason}\n")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"verified={str(verified).lower()}\n")


if __name__ == "__main__":
    main()
