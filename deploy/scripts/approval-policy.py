#!/usr/bin/env python3
"""Refuse a promotion that skips a stage, or whose environment has lost its approvers.

`deploy/environments.json` is the release lifecycle. dev takes every release built from
`main`, automatically. Every other estate takes a release only from the one it is
`promoted_from` (qc from dev, production from qc), and only a release that already
deployed SUCCESSFULLY there. GitHub's own deployment records decide that, not a file in
the repository, so a hand-made tag on an untested commit cannot reach qc or production.

Each promoted-to estate must also still require a reviewer in its GitHub environment (the
QC team on qc, the approvers on production), so removing a gate makes the next promotion
fail instead of silently letting releases through.

    approval-policy.py --repo OWNER/REPO --environment qc --ref "$GITHUB_REF" --sha "$GITHUB_SHA"
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
#: The tags Stage 4 of the release pipeline (deploy.yml) mints: release-YYYYMMDD.N
RELEASE_REF = re.compile(r"refs/tags/(release-[0-9]{8}\.[0-9]+)")
COMMIT = re.compile(r"[0-9a-f]{40}")


def api(path: str):
    result = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"Cannot access {path}: {result.stderr.strip()}")
    return json.loads(result.stdout)


def lifecycle() -> dict[str, str | None]:
    """Each estate, and the one it takes releases from (None: straight from main)."""
    configs = json.loads((ROOT / "deploy/environments.json").read_text(encoding="utf-8"))
    return {name: config.get("promoted_from") for name, config in configs.items()}


def same_environment(first: str, second: str) -> bool:
    # GitHub matches environment names case-insensitively: `production` is `Production`.
    return first.casefold() == second.casefold()


def policy(environment: dict) -> dict:
    rules = environment.get("protection_rules", [])
    unsupported = {rule["type"] for rule in rules} - {
        "required_reviewers",
        "wait_timer",
        "branch_policy",
    }
    if unsupported:
        raise ValueError(f"Unsupported protection rules: {unsupported}")
    approval = next((rule for rule in rules if rule["type"] == "required_reviewers"), {})
    reviewers = sorted(
        (
            {"type": reviewer["type"], "id": reviewer["reviewer"]["id"]}
            for reviewer in approval.get("reviewers", [])
        ),
        key=lambda item: (item["type"], item["id"]),
    )
    if not reviewers:
        raise ValueError(f"{environment.get('name', 'Environment')} has no required reviewers")
    return {
        "reviewers": reviewers,
        "prevent_self_review": approval.get("prevent_self_review", False),
        "wait_timer": next(
            (rule["wait_timer"] for rule in rules if rule["type"] == "wait_timer"), 0
        ),
    }


def reached(repo: str, sha: str, environment: str) -> bool:
    """Did this commit ever deploy successfully to `environment`?

    Ever, not "is it there now": when a newer release deploys, GitHub marks the older
    deployment inactive, and a release QC approved yesterday must stay promotable.
    """
    for deployment in api(f"repos/{repo}/deployments?sha={sha}&per_page=100"):
        if deployment.get("sha") != sha:
            continue
        if not same_environment(deployment.get("environment", ""), environment):
            continue
        statuses = api(f"repos/{repo}/deployments/{deployment['id']}/statuses?per_page=100")
        if any(status.get("state") == "success" for status in statuses):
            return True
    return False


def check(repo: str, target: str, ref: str, sha: str) -> str:
    chain = lifecycle()
    if target not in chain:
        raise ValueError(f"Unknown environment {target}; environments.json has {', '.join(chain)}")
    source = chain[target]
    if source is None:
        raise ValueError(f"{target} is not promoted to: it takes every release from main itself")
    match = RELEASE_REF.fullmatch(ref)
    if not match:
        raise ValueError(
            f"Promote a release, not {ref}: start this workflow from a release tag "
            "(Run workflow -> Use workflow from -> Tags -> release-...)"
        )
    release = match.group(1)
    if not COMMIT.fullmatch(sha):
        raise ValueError(f"{release} does not resolve to a commit")
    environments = api(f"repos/{repo}/environments?per_page=100").get("environments", [])
    gate = next((env for env in environments if same_environment(env["name"], target)), None)
    if gate is None:
        raise ValueError(f"GitHub has no {target} environment (Settings -> Environments)")
    reviewers = policy(gate)["reviewers"]
    if not reached(repo, sha, source):
        remedy = (
            f"Promote it to {source} first."
            if chain[source] is not None
            else f"Only its release pipeline run deploys {source}; re-run that run's failed jobs."
        )
        raise ValueError(
            f"{release} never deployed successfully to {source}, and {target} only takes "
            f"releases that did. {remedy}"
        )
    return (
        f"PASS {release} may enter {target}: it deployed to {source}; {len(reviewers)} reviewer(s)"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    parser.add_argument("--environment", required=True)
    parser.add_argument("--ref", required=True)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args()
    print(check(args.repo, args.environment, args.ref, args.sha))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError) as error:
        raise SystemExit(str(error)) from error
