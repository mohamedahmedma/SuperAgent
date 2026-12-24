#!/usr/bin/env python3
"""Say, on every dev and qc release, whether that estate signs with production's key.

Every estate's identity mints tokens with the same issuer and audience (the `schoolauth`
defaults), so a token is accepted wherever its signing key is trusted. dev and qc start as
a copy of production's `.env`, `IDENTITY_PRIVATE_KEY_PEM` included, so for now every token
they sign, for whatever user and role it names, is a production token too. That is chosen
for this phase of the project (deploy/ENVIRONMENTS.md); this keeps it visible as a warning
until an estate gets a key of its own. An estate that publishes no key at all still fails.

Each estate publishes its public keys at `/.well-known/jwks.json` on its SuperAgent host,
and a key id is derived from the public key, so this compares them from outside, wherever
the estates are hosted. verify-public-endpoints.sh runs it after every dev and qc release.

    check-signing-key.py --environment dev
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRODUCTION = "production"


def superagent_domain(environment: str) -> str:
    configs = json.loads((ROOT / "deploy/environments.json").read_text(encoding="utf-8"))
    if environment not in configs:
        raise ValueError(
            f"Unknown environment {environment}; environments.json has {', '.join(configs)}"
        )
    return configs[environment]["domains"]["superagent"]


def key_ids(domain: str, attempts: int = 5, delay: float = 5.0) -> set[str]:
    """The ids of the signing keys `domain` publishes, retried like the curl checks."""
    url = f"https://{domain}/.well-known/jwks.json"
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(url, timeout=20) as response:
                document = json.load(response)
            if not isinstance(document, dict):
                raise ValueError("not a JSON object")
            return {key["kid"] for key in document.get("keys", []) if key.get("kid")}
        # OSError covers refused, reset, timed out and HTTP errors; ValueError a page that
        # is not a key set, such as the frontend's index.html.
        except (OSError, ValueError) as error:
            if attempt == attempts:
                raise RuntimeError(f"{url} did not answer with a key set: {error}") from error
            time.sleep(delay)
    raise AssertionError("unreachable")


def check(environment: str, fetch=key_ids) -> str:
    if environment == PRODUCTION:
        raise ValueError("production is the estate the others are compared with")
    domain = superagent_domain(environment)
    own = fetch(domain)
    if not own:
        raise ValueError(f"{domain} publishes no signing key")
    try:
        production = fetch(superagent_domain(PRODUCTION))
    except RuntimeError as error:
        # Production being down is its own alarm; it must not fail a dev or qc release.
        return f"::warning::{environment}'s signing key was not compared with production's: {error}"
    shared = own & production
    if shared:
        return (
            f"::warning::{environment} signs tokens with production's key "
            f"({', '.join(sorted(shared))}), so production accepts every token {environment} "
            "issues. Shared on purpose for now; to separate them, delete "
            f"IDENTITY_PRIVATE_KEY_PEM and IDENTITY_PRIVATE_KEY_FILE from {environment}'s .env "
            "(identity then creates a key of its own) and run "
            "`bash deploy/scripts/apply-env.sh identity` in the estate's directory."
        )
    return f"OK {environment} signs with its own key"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--environment", required=True)
    args = parser.parse_args()
    print(check(args.environment))


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError) as error:
        raise SystemExit(str(error)) from error
