#!/usr/bin/env python3
"""Fail the release unless the GitHub Production environment still requires a reviewer.

Production is the only GitHub deployment gate. Dev and test are local estates and are
not GitHub environments, so they are deliberately not checked here.
"""

from __future__ import annotations

import argparse
import json
import subprocess

GATED_ENVIRONMENT = "Production"


def api(path: str) -> dict:
    result = subprocess.run(["gh", "api", path], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"Cannot access {path}: {result.stderr.strip()}")
    return json.loads(result.stdout)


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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", required=True)
    args = parser.parse_args()
    gate = policy(api(f"repos/{args.repo}/environments/{GATED_ENVIRONMENT}"))
    print(f"PASS {GATED_ENVIRONMENT}: {len(gate['reviewers'])} required reviewer(s)")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError) as error:
        raise SystemExit(str(error)) from error
