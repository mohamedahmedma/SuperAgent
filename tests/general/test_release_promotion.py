"""A release is built once, reaches dev by itself, and qc and production only by promotion.

The lifecycle is `deploy/environments.json`: dev takes every release built from main, qc a
release that deployed on dev, production one that deployed on qc. These tests pin what
makes that hold: the frozen image versions, the approval gates, the stage that cannot be
skipped, and a workflow graph that can deploy nothing else.
"""

import importlib.util
import io
import json
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"deploy/scripts/{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def workflow(name):
    return yaml.load((ROOT / f".github/workflows/{name}").read_text(), Loader=yaml.BaseLoader)


manifest = load_script("release-manifest")
approvals = load_script("approval-policy")
render = load_script("render-environments")
signing = load_script("check-signing-key")
_spec = importlib.util.spec_from_file_location(
    "ci_passed_on_pr", ROOT / ".github/scripts/ci-passed-on-pr.py"
)
skip_ci = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(skip_ci)
REPO = "mohamedahmedma/SuperAgent"
HEAD = "c" * 40
PREFIX = "ghcr.io/mohamedahmedma/superagent"
OLD = "a" * 40
NEW = "b" * 40


def previous_release():
    return {
        "release": OLD,
        "prefix": PREFIX,
        "images": {service: OLD for service in manifest.SERVICES},
    }


class FrozenImageTests(unittest.TestCase):
    def test_incremental_candidate_keeps_unchanged_versions(self):
        baseline = previous_release()
        baseline["images"]["sis"] = "c" * 40
        candidate = manifest.prepare(NEW, PREFIX, ["backend"], baseline)
        self.assertEqual(candidate["images"]["backend"], NEW)
        for service in ("frontend", "identity", "records", "sis"):
            self.assertEqual(candidate["images"][service], baseline["images"][service])
        self.assertEqual(baseline["images"]["backend"], OLD)

    def test_missing_baseline_requires_building_every_service(self):
        with self.assertRaises(ValueError):
            manifest.prepare(NEW, PREFIX, ["backend"], None)
        candidate = manifest.prepare(NEW, PREFIX, list(manifest.SERVICES), None)
        self.assertEqual(set(candidate["images"].values()), {NEW})

    def test_mutable_or_injected_tag_cannot_be_promoted(self):
        for tag in ("stable", "latest", "$(echo injected)", OLD + "\nEXTRA=value"):
            with self.subTest(tag=tag):
                baseline = previous_release()
                baseline["images"]["sis"] = tag
                with self.assertRaises(ValueError):
                    manifest.prepare(NEW, PREFIX, ["backend"], baseline)

    def test_different_registry_cannot_supply_the_baseline(self):
        with self.assertRaises(ValueError):
            manifest.prepare(NEW, "ghcr.io/another/superagent", ["backend"], previous_release())

    def test_untrusted_workflow_artifacts_cannot_supply_image_versions(self):
        artifact = {
            "id": 123,
            "expired": False,
            "workflow_run": {"head_sha": OLD, "head_branch": "main", "id": 456},
        }
        for event, repo, path in (
            ("pull_request", "mohamedahmedma/SuperAgent", ".github/workflows/deploy.yml"),
            ("push", "someone/Fork", ".github/workflows/deploy.yml"),
            ("push", "mohamedahmedma/SuperAgent", ".github/workflows/other.yml"),
        ):
            with self.subTest(event=event, repo=repo, path=path):
                run = {
                    "conclusion": "success",
                    "path": path,
                    "event": event,
                    "head_repository": {"full_name": repo},
                }
                with patch.object(
                    manifest,
                    "api",
                    side_effect=[
                        json.dumps({"artifacts": [artifact]}).encode(),
                        json.dumps(run).encode(),
                    ],
                ) as api:
                    with self.assertRaises(ValueError):
                        manifest.baseline("mohamedahmedma/SuperAgent", OLD)
                    self.assertEqual(api.call_count, 2)

    def test_successful_production_artifact_is_reused_without_extracting_paths(self):
        artifact = {
            "id": 123,
            "expired": False,
            "workflow_run": {"head_sha": OLD, "head_branch": "main", "id": 456},
        }
        run = {
            "conclusion": "success",
            "path": ".github/workflows/deploy.yml",
            "event": "push",
            "head_repository": {"full_name": "mohamedahmedma/SuperAgent"},
        }
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as zipped:
            zipped.writestr("release-manifest.json", json.dumps(previous_release()))
            zipped.writestr("../../untrusted-file", "must never be extracted")
        with patch.object(
            manifest,
            "api",
            side_effect=[
                json.dumps({"artifacts": [artifact]}).encode(),
                json.dumps(run).encode(),
                buffer.getvalue(),
            ],
        ):
            self.assertEqual(
                manifest.baseline("mohamedahmedma/SuperAgent", OLD), previous_release()
            )


class ApprovalTests(unittest.TestCase):
    def test_an_environment_without_reviewers_is_not_a_valid_gate(self):
        for rules in ([], [{"type": "wait_timer", "wait_timer": 10}]):
            with self.assertRaises(ValueError):
                approvals.policy({"name": "test", "protection_rules": rules})

    def test_policy_retains_reviewers_self_review_and_timer(self):
        payload = approvals.policy(
            {
                "name": "Production",
                "can_admins_bypass": False,
                "deployment_branch_policy": None,
                "protection_rules": [
                    {
                        "type": "required_reviewers",
                        "prevent_self_review": True,
                        "reviewers": [
                            {"type": "User", "reviewer": {"id": 22}},
                            {"type": "Team", "reviewer": {"id": 11}},
                        ],
                    },
                    {"type": "wait_timer", "wait_timer": 15},
                ],
            }
        )
        self.assertEqual(
            payload["reviewers"], [{"type": "Team", "id": 11}, {"type": "User", "id": 22}]
        )
        self.assertTrue(payload["prevent_self_review"])
        self.assertEqual(payload["wait_timer"], 15)

    def test_unknown_protection_is_not_silently_dropped(self):
        with self.assertRaises(ValueError):
            approvals.policy({"protection_rules": [{"type": "custom_protection"}]})


SHA = "d" * 40
RELEASE = "refs/tags/release-20261224.1"


def gate(name, reviewers):
    approval = [
        {
            "type": "required_reviewers",
            "reviewers": [{"type": "User", "reviewer": {"id": n}} for n in range(reviewers)],
        }
    ]
    return {"name": name, "protection_rules": approval if reviewers else []}


class LifecycleTests(unittest.TestCase):
    """qc takes only what deployed on dev, production only what deployed on qc."""

    def github(self, deployments=(), statuses=None, environments=None):
        """GitHub's answers: deployments are (sha, environment), statuses by their index."""
        statuses = statuses or {}
        environments = environments or [gate("dev", 0), gate("qc", 1), gate("Production", 2)]

        def answer(path):
            if "/environments" in path:
                return {"environments": environments}
            if "/statuses" in path:
                return [{"state": state} for state in statuses.get(int(path.split("/")[-2]), [])]
            if "/deployments?" in path:
                return [
                    {"id": index, "sha": sha, "environment": environment}
                    for index, (sha, environment) in enumerate(deployments)
                ]
            raise AssertionError(f"unexpected call {path}")

        return patch.object(approvals, "api", side_effect=answer)

    def test_the_lifecycle_is_dev_then_qc_then_production(self):
        self.assertEqual(approvals.lifecycle(), {"dev": None, "qc": "dev", "production": "qc"})

    def test_qc_takes_a_release_that_deployed_on_dev_even_after_dev_moved_on(self):
        # GitHub marks a deployment inactive once a newer one succeeds; it still counts.
        with self.github([(SHA, "dev")], {0: ["inactive", "success", "in_progress"]}):
            self.assertTrue(approvals.check(REPO, "qc", RELEASE, SHA).startswith("PASS"))

    def test_production_takes_a_release_that_deployed_on_qc(self):
        # The existing GitHub environment is `Production`; names match case-insensitively.
        with self.github([(SHA, "dev"), (SHA, "qc")], {0: ["success"], 1: ["success"]}):
            self.assertTrue(approvals.check(REPO, "production", RELEASE, SHA).startswith("PASS"))

    def test_a_stage_cannot_be_skipped(self):
        other = "e" * 40
        for target, deployments, statuses in (
            ("qc", [], {}),
            ("qc", [(SHA, "dev")], {0: ["failure", "in_progress"]}),
            ("qc", [(other, "dev")], {0: ["success"]}),
            ("production", [(SHA, "dev")], {0: ["success"]}),
            ("production", [(SHA, "dev"), (SHA, "qc")], {0: ["success"], 1: ["error"]}),
        ):
            with self.subTest(target=target, deployments=deployments, statuses=statuses):
                with self.github(deployments, statuses):
                    with self.assertRaisesRegex(ValueError, "never deployed successfully"):
                        approvals.check(REPO, target, RELEASE, SHA)

    def test_only_a_release_tag_can_be_promoted(self):
        for ref in ("refs/heads/main", "refs/tags/v1.0", "refs/tags/release-latest", "main"):
            with self.subTest(ref=ref):
                with self.github(), self.assertRaisesRegex(ValueError, "Promote a release"):
                    approvals.check(REPO, "qc", ref, SHA)

    def test_dev_is_never_promoted_to(self):
        with self.github(), self.assertRaisesRegex(ValueError, "not promoted to"):
            approvals.check(REPO, "dev", RELEASE, SHA)

    def test_a_promoted_to_environment_must_keep_its_reviewers(self):
        for environments in (
            [gate("dev", 0), gate("qc", 0), gate("Production", 1)],
            [gate("dev", 0), gate("Production", 1)],
        ):
            with self.subTest(environments=[env["name"] for env in environments]):
                with self.github([(SHA, "dev")], {0: ["success"]}, environments):
                    with self.assertRaisesRegex(ValueError, "no required reviewers|no qc"):
                        approvals.check(REPO, "qc", RELEASE, SHA)


class ReleasePipelineTests(unittest.TestCase):
    """deploy.yml builds a release once and deploys dev; it can deploy nothing else."""

    def test_every_release_goes_to_dev_and_nowhere_else(self):
        pipeline = workflow("deploy.yml")
        jobs = pipeline["jobs"]
        self.assertEqual(pipeline["on"]["push"]["branches"], ["main"])
        self.assertNotIn("inputs", pipeline["on"]["workflow_dispatch"] or {})
        entry = [name for name, source in approvals.lifecycle().items() if source is None]
        deploys = {
            name: job
            for name, job in jobs.items()
            if job.get("uses") == "./.github/workflows/deploy-environment.yml"
        }
        self.assertEqual(list(deploys), ["deploy-dev"])
        self.assertEqual(deploys["deploy-dev"]["with"], {"environment": entry[0]})
        self.assertEqual(jobs["deploy-dev"]["needs"], ["changes", "cd-release-ready"])
        self.assertIn("needs.cd-release-ready.result == 'success'", jobs["deploy-dev"]["if"])
        # No job here holds an environment of its own: nothing waits for an approval, and
        # no other estate can be reached from a push.
        for name, job in jobs.items():
            with self.subTest(job=name):
                self.assertNotIn("environment", job)

    def test_a_release_is_tagged_only_once_dev_has_it(self):
        jobs = workflow("deploy.yml")["jobs"]
        self.assertEqual(jobs["publish-release"]["needs"], "deploy-dev")
        self.assertIn("needs.deploy-dev.result == 'success'", jobs["publish-release"]["if"])
        self.assertEqual(jobs["publish-release"]["permissions"], {"contents": "write"})
        self.assertNotIn("permissions", jobs["deploy-dev"])

    def test_ci_runs_unless_the_pr_already_passed_it(self):
        jobs = workflow("deploy.yml")["jobs"]
        self.assertEqual(jobs["ci"]["needs"], "verify")
        self.assertEqual(jobs["ci"]["if"], "needs.verify.outputs.verified != 'true'")
        self.assertIn("needs.ci.result == 'success'", jobs["changes"]["if"])
        self.assertIn("needs.changes.outputs.deploy == 'true'", jobs["deploy-dev"]["if"])

    def test_jobs_after_a_skipped_ci_do_not_inherit_the_skip(self):
        # A plain `if:` implies success(), which is false when any upstream job (Stage 1
        # CI, skipped as already passed on the PR) was skipped - the job silently skips.
        jobs = workflow("deploy.yml")["jobs"]
        for name, job in jobs.items():
            if name in ("verify", "ci"):
                continue
            with self.subTest(job=name):
                self.assertIn("!cancelled()", job.get("if", ""))

    def test_original_granular_cd_jobs_and_stages_remain(self):
        jobs = workflow("deploy.yml")["jobs"]
        self.assertEqual(jobs["ci"]["name"], "Stage 1 - CI")
        self.assertEqual(jobs["changes"]["name"], "Stage 2 - Detect changed services")
        for service in manifest.SERVICES:
            job = jobs[f"cd-publish-{service}"]
            self.assertEqual(job["needs"], "changes")
            self.assertIn(f"needs.changes.outputs.{service}", job["if"])
        self.assertEqual(jobs["deploy-dev"]["name"], "Stage 3 - Deploy dev")
        self.assertEqual(jobs["publish-release"]["name"], "Stage 4 - Publish the release for QC")


class PromotionWorkflowTests(unittest.TestCase):
    """promote.yml moves one built release into qc or production, and rebuilds nothing."""

    def test_qc_and_production_are_reached_only_by_promotion(self):
        promote = workflow("promote.yml")
        self.assertEqual(list(promote["on"]), ["workflow_dispatch"])
        promoted = [name for name, source in approvals.lifecycle().items() if source]
        options = promote["on"]["workflow_dispatch"]["inputs"]["environment"]["options"]
        self.assertEqual(options, promoted)
        deploy = promote["jobs"]["deploy"]
        self.assertEqual(deploy["uses"], "./.github/workflows/deploy-environment.yml")
        self.assertEqual(deploy["with"], {"environment": "${{ inputs.environment }}"})
        self.assertEqual(deploy["needs"], "check")
        self.assertEqual(promote["jobs"]["record"]["needs"], "deploy")

    def test_promotion_checks_the_lifecycle_and_rebuilds_nothing(self):
        jobs = workflow("promote.yml")["jobs"]
        for name, job in jobs.items():
            for step in job.get("steps", []):
                with self.subTest(job=name, step=step.get("name", step.get("uses"))):
                    self.assertNotIn("build-push-action", step.get("uses", ""))
                    self.assertNotIn("docker build", step.get("run", ""))
        script = "\n".join(step.get("run", "") for step in jobs["check"]["steps"])
        self.assertIn('approval-policy.py --repo "$GITHUB_REPOSITORY"', script)
        self.assertIn('--ref "$GITHUB_REF" --sha "$GITHUB_SHA"', script)
        self.assertIn('release-manifest.py fetch --repo "$GITHUB_REPOSITORY"', script)
        upload = next(
            step
            for step in jobs["check"]["steps"]
            if step.get("uses") == "actions/upload-artifact@v4"
        )
        self.assertEqual(upload["with"]["name"], "release-manifest-${{ github.sha }}")

    def test_no_other_workflow_can_deploy_an_estate(self):
        callers = set()
        for path in sorted((ROOT / ".github/workflows").glob("*.yml")):
            for name, job in workflow(path.name)["jobs"].items():
                if job.get("uses") == "./.github/workflows/deploy-environment.yml":
                    callers.add((path.name, name))
        self.assertEqual(callers, {("deploy.yml", "deploy-dev"), ("promote.yml", "deploy")})

    def test_deployment_uses_the_named_environment_and_same_artifact(self):
        child = workflow("deploy-environment.yml")
        self.assertEqual(list(child["on"]), ["workflow_call"])
        self.assertEqual(child["on"]["workflow_call"]["inputs"]["environment"]["required"], "true")
        job = child["jobs"]["deploy"]
        self.assertEqual(job["environment"]["name"], "${{ inputs.environment }}")
        artifact = next(
            step for step in job["steps"] if step.get("uses") == "actions/download-artifact@v4"
        )
        self.assertEqual(artifact["with"]["name"], "release-manifest-${{ github.sha }}")

    def test_every_estate_can_bootstrap_from_its_own_secret(self):
        env = workflow("deploy-environment.yml")["jobs"]["deploy"]["env"]
        for estate in approvals.lifecycle():
            name = "PROD_ENV_FILE" if estate == "production" else f"{estate.upper()}_ENV_FILE"
            with self.subTest(estate=estate):
                self.assertEqual(env.get(name), f"${{{{ secrets.{name} }}}}")

    def test_dev_and_qc_otherwise_start_as_a_copy_of_production(self):
        steps = workflow("deploy-environment.yml")["jobs"]["deploy"]["steps"]
        script = next(step["run"] for step in steps if ".env" in step.get("name", ""))
        own, copy, fail = (
            script.index('if [ -n "${!secret:-}" ]'),
            script.index("cp '$PRODUCTION_PATH/.env'"),
            script.index("::error::$secret is missing"),
        )
        # Its own secret first, then production's file, and nothing else.
        self.assertLess(own, copy)
        self.assertLess(copy, fail)
        # Never for production itself, and dev and qc always get their own stack name.
        self.assertIn('elif [ "$TARGET_ENVIRONMENT" != production ]', script[own:copy])
        self.assertIn("sed -i '/^STACK_NAME=/d'", script[fail:])
        # Created only when the estate has none: a later release never replaces it.
        self.assertTrue(script.index("if ! remote \"test -s '$DEPLOY_PATH/.env'\"") < own)


class TopologyTests(unittest.TestCase):
    """dev and qc mirror production's two hosts, with their name after the first label."""

    def test_generated_topology_is_current(self):
        expected = render.artifacts()
        for path, content in expected.items():
            with self.subTest(path=path.relative_to(ROOT).as_posix()):
                self.assertEqual(path.read_text(encoding="utf-8"), content)
        self.assertEqual(render.stale(expected), [])

    def test_an_estate_is_named_inside_the_production_address(self):
        self.assertEqual(render.labelled("superagent.aurexis.cc", "qc"), "superagent.qc.aurexis.cc")
        self.assertEqual(render.labelled("sis.aurexis.cc", "dev"), "sis.dev.aurexis.cc")

    def test_only_one_straight_promotion_path_is_accepted(self):
        def estates(**sources):
            return {name: {"promoted_from": source} for name, source in sources.items()}

        self.assertEqual(
            render.lifecycle(estates(dev=None, qc="dev", production="qc")),
            ["dev", "qc", "production"],
        )
        for broken in (
            estates(dev=None, qc=None, production="qc"),  # two entries from main
            estates(dev=None, qc="dev", production="dev"),  # a fork: production skips qc
            estates(dev=None, production="dev", qc="production"),  # production not last
            estates(dev=None, qc="qc", production="dev"),  # qc off the path
            estates(dev=None, qc="staging", production="qc"),  # unknown source
        ):
            with self.subTest(broken=broken), self.assertRaises(AssertionError):
                render.lifecycle(broken)

    def test_only_dev_and_qc_ask_search_engines_to_stay_away(self):
        for path, content in render.artifacts().items():
            if path.suffix != ".conf":
                continue
            with self.subTest(path=path.relative_to(ROOT).as_posix()):
                marked = "X-Robots-Tag" in content
                self.assertEqual(marked, path.parent.name != "production")


class SigningKeyTests(unittest.TestCase):
    """A dev or qc estate that signs with production's key is reported on every release."""

    DEV = "superagent.dev.aurexis.cc"
    PRODUCTION = "superagent.aurexis.cc"

    def published(self, keys):
        def fetch(domain):
            if isinstance(keys[domain], Exception):
                raise keys[domain]
            return keys[domain]

        return fetch

    def test_an_estate_with_a_key_of_its_own_passes(self):
        fetch = self.published({self.DEV: {"dev1"}, self.PRODUCTION: {"prod1"}})
        self.assertEqual(signing.check("dev", fetch), "OK dev signs with its own key")

    def test_an_estate_signing_with_productions_key_is_warned_about(self):
        # Shared on purpose for now, so a warning, not a failure. Production mid-rotation
        # publishes two keys; sharing either one is enough.
        fetch = self.published({self.DEV: {"prod1"}, self.PRODUCTION: {"prod0", "prod1"}})
        message = signing.check("dev", fetch)
        self.assertTrue(message.startswith("::warning::dev signs tokens with production's key"))
        self.assertIn("IDENTITY_PRIVATE_KEY_PEM", message)

    def test_an_estate_must_publish_a_key(self):
        for keys in (set(), RuntimeError("did not answer")):
            with self.subTest(keys=keys):
                fetch = self.published({self.DEV: keys, self.PRODUCTION: {"prod1"}})
                with self.assertRaises((ValueError, RuntimeError)):
                    signing.check("dev", fetch)

    def test_production_being_down_does_not_fail_dev(self):
        fetch = self.published({self.DEV: {"dev1"}, self.PRODUCTION: RuntimeError("down")})
        self.assertTrue(signing.check("dev", fetch).startswith("::warning::dev's signing key"))

    def test_production_is_not_compared_with_itself(self):
        with self.assertRaises(ValueError):
            signing.check("production", self.published({}))

    def test_key_ids_come_from_the_published_key_set(self):
        document = json.dumps({"keys": [{"kid": "abc", "kty": "RSA"}, {"kty": "RSA"}]})
        with patch("urllib.request.urlopen", return_value=io.BytesIO(document.encode())):
            self.assertEqual(signing.key_ids(self.DEV, attempts=1), {"abc"})

    def test_a_page_that_is_not_a_key_set_is_an_error(self):
        # The frontend answers an unrouted path with its index.html, and a 200.
        responses = [io.BytesIO(b"<!doctype html>"), io.BytesIO(b"[]")]
        with patch("urllib.request.urlopen", side_effect=responses):
            with self.assertRaisesRegex(RuntimeError, "did not answer with a key set"):
                signing.key_ids(self.DEV, attempts=2, delay=0)

    def test_every_dev_and_qc_verification_runs_it(self):
        script = (ROOT / "deploy/scripts/verify-public-endpoints.sh").read_text(encoding="utf-8")
        production, others = script.split("\nelse\n", 1)
        self.assertNotIn("check-signing-key.py", production)
        self.assertIn('check-signing-key.py" --environment "$DEPLOY_ENVIRONMENT"', others)


class SkipCiOnMergeTests(unittest.TestCase):
    """CI is skipped after a merge only when the PR's CI tested exactly this tree."""

    def answers(self, *, pr=f"7 {HEAD}", passed="1", status="ahead", trees=("t1", "t1")):
        def gh(path, jq):
            if path.endswith("/pulls"):
                return pr
            if "/actions/workflows/ci.yml/runs" in path:
                return passed
            if "/compare/" in path:
                return status
            if path.endswith(NEW):
                return trees[0]
            return trees[1]

        return gh

    def decide(self, event="push", **answers):
        with patch.object(skip_ci, "gh", side_effect=self.answers(**answers)):
            return skip_ci.decide(REPO, NEW, OLD, event)

    def test_up_to_date_pr_with_green_ci_skips(self):
        self.assertEqual(self.decide()[0], True)
        self.assertEqual(self.decide(status="identical")[0], True)

    def test_every_other_case_runs_ci(self):
        for case in (
            {"event": "workflow_dispatch"},
            {"pr": ""},
            {"pr": "null null"},
            {"passed": "0"},
            {"passed": ""},
            {"status": "diverged"},
            {"status": "behind"},
            {"trees": ("t1", "t2")},
            {"trees": ("", "")},
        ):
            with self.subTest(case=case):
                self.assertFalse(self.decide(**case)[0])


if __name__ == "__main__":
    unittest.main()
