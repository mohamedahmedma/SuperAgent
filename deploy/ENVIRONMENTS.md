# Deployment environments

Three estates, and one release that moves through them in order:

| | dev | qc | production |
| --- | --- | --- | --- |
| SuperAgent | https://superagent.dev.aurexis.cc | https://superagent.qc.aurexis.cc | https://superagent.aurexis.cc |
| SIS | https://sis.dev.aurexis.cc/ui/ | https://sis.qc.aurexis.cc/ui/ | https://sis.aurexis.cc/ui/ |
| Takes | every release built from `main`, automatically | a release that deployed on dev, once a qc reviewer approves | a release that deployed on qc, once a Production reviewer approves |
| Server directory | `/opt/superagent-dev` | `/opt/superagent-qc` | `/opt/superagent` |
| Compose project | `superagent-dev` | `superagent-qc` | `superagent` |

Parents and staff only ever see production. dev and qc have the same two hosts with the
estate's name after the first label, and ask search engines not to index them.

`deploy/environments.json` is the source of truth: the estates, the order a release moves
through them (`promoted_from`), their hosts and their host ports. After editing it, run
`python deploy/scripts/render-environments.py` to regenerate the profiles, Nginx vhosts,
DNS records and [ENVIRONMENT_LINKS.md](ENVIRONMENT_LINKS.md), which also lists the SSH
tunnels to each estate's databases and consoles.

## How a release moves

1. **Merge a pull request to `main`.** The *Release pipeline* (`deploy.yml`) confirms CI,
   rebuilds only the images that changed, and freezes the release: the exact image of all
   five services. It deploys that to **dev with no approval**, then tags the commit
   `release-YYYYMMDD.N` and publishes a GitHub pre-release listing what changed since the
   release before. A push that changes nothing that ships (tests, docs, CI) makes no
   release.
2. **QC takes a release to test.** *Actions → Promote release → Run workflow*. Under
   *Use workflow from*, open **Tags** and pick the release, choose environment **qc**, and
   run it. The run checks that this release deployed successfully on dev, then waits for a
   qc reviewer (*Review deployments → Approve and deploy*). The same images go to qc, with
   the release's own copy of the deploy scripts.
3. **QC passes it.** The same, with environment **production**. The run checks that the
   release deployed successfully on qc, then waits for a Production reviewer. Afterwards
   GitHub shows it as the *Latest* release.

dev keeps moving while QC tests: every merge replaces what dev runs, and qc stays on its
release until someone promotes another one there.

To see what each estate runs, open *Deployments* in the repository's sidebar, or:

```sh
git fetch --tags --force
git log --oneline --no-walk --decorate dev-deployed qc-deployed production-deployed
```

**Rolling back** is promoting the previous good release again: its images still exist,
unchanged, so nothing is rebuilt. This works for 90 days after a release was made, while
its manifest artifact is kept. Database migrations are forward-only, so keep each one
compatible with the release before it, and back up before a release with an incompatible
schema change.

## What is enforced, and where

- **Built once.** Images are tagged with commit SHAs and frozen in the release manifest.
  Promotion has no build step, and the server refuses any mutable tag
  (`release-manifest.py`, `release-environment.sh`).
- **No stage can be skipped.** `approval-policy.py` reads GitHub's own deployment records:
  qc takes only a commit with a successful dev deployment, production only one with a
  successful qc deployment. A tag made by hand on an untested commit is refused.
- **The gates cannot be removed quietly.** The same script fails a promotion when qc or
  Production no longer has required reviewers.
- **Only reviewed code.** dev deploys only from `main`; qc and production only from a
  release tag. The manifest must come from a successful Release pipeline run on `main`.
- **Isolation.** Each estate has its own directory, compose project, containers, networks,
  volumes (database, vectors, files), loopback ports and `.env`. CI checks the resolved
  compose files of all three (`check-environment-isolation.py`). For now dev and qc share
  production's keys and passwords (see *Each estate's `.env`*), and every dev and qc deploy
  warns that they sign with production's key (`check-signing-key.py`).
- **Every deploy proves itself.** Each service's running image must match the manifest,
  health and readiness must pass locally, and the public URLs must answer from outside the
  server. dev and qc must also be served by their own vhost (it sends `X-Robots-Tag`). A
  failed release restores the estate's previous images.

## One-time setup

Do this **before merging** the change that introduced this pipeline. Its own Release
pipeline run is the first to deploy dev, and fails at *Stage 3 - Deploy dev* without it.
That failure is harmless: production is not touched, and you re-run the failed jobs once
the setup is done.

### 1. DNS (Namecheap)

Add four A records, all pointing at `13.140.153.131`: `superagent.dev`, `sis.dev`,
`superagent.qc`, `sis.qc` (also in `dns-records.csv`). Certificates are issued by the
first deploy of each estate, and only once DNS answers.

The old hash-named records (`dev-…-b43d422afead4b89c57c5034`,
`test-…-2c70f5816cf684210e323910`, twenty in all) were never served and can be deleted.

### 2. GitHub environments

*Settings → Environments*:

| Environment | Required reviewers | Deployment branches and tags | Secret |
| --- | --- | --- | --- |
| `dev` | none | *Selected*: branch `main` | `DEV_ENV_FILE`, optional (see 3) |
| `qc` | the QC people; leave *Prevent self-review* off so they can approve their own runs | *Selected*: branch `main`, tag `release-*` | `QC_ENV_FILE`, optional (see 3) |
| `Production` (exists) | keep its reviewers | *Selected*: branch `main`, tag `release-*` | `PROD_ENV_FILE` (exists) |

- Starting *Run workflow* needs **Write** access to the repository; approving needs Read.
  On qc and Production, untick *Allow administrators to bypass configured protection
  rules* if not even an administrator may deploy there without a reviewer.
- `main` stays allowed on qc and Production only so the *Seed Arabic showcase* workflow can
  reach them. Deploys there come only from release tags, and the workflows check it.
- `DEPLOY_PASSWORD`, `DEPLOY_KNOWN_HOSTS` and `LETSENCRYPT_EMAIL` must reach dev and qc
  too. As repository secrets they already do; a secret of the Production environment only
  must be added to dev and qc as well. The same goes for the `DEPLOY_HOST`, `DEPLOY_PORT`
  and `DEPLOY_USER` variables.
- Later, for a QC gate that nobody can go around, keep `DEPLOY_PASSWORD` only in the three
  environments. A repository secret is readable by any workflow that anyone with Write
  access pushes on any branch, and this password opens the server all three estates run on.

### 3. Each estate's `.env`

An estate's `.env` is created once, by its first deploy, at `/opt/superagent-<env>/.env`.
After that, the file on the server is the truth, exactly as for production, and changes
go through `apply-env.sh`.

**For now, dev and qc share production's keys and passwords**, to keep development simple.
Their first deploy copies production's `.env` on the server and changes only `STACK_NAME`,
to `superagent-dev` or `superagent-qc`. Every release checks that line: without it, a plain
`docker compose` typed in their directory manages production's containers. Each estate
still has its own databases, files and containers. Sharing the file means:

- **Tokens.** Every estate signs with the same issuer, audience and key, so production
  accepts a token issued by dev or qc, for the same user id and role. Every dev and qc
  deploy repeats this as a warning (`check-signing-key.py`).
- **WhatsApp sign-in** does not complete on dev or qc: Meta delivers the number's messages
  to production's webhook only.
- **LangSmith** traces from dev and qc land in production's project.
- **Provider keys** (LLM, embeddings, search) share their rate limits: a heavy test on qc
  can slow production's answers.

To give an estate settings of its own: before its first deploy, add `DEV_ENV_FILE` or
`QC_ENV_FILE` with its whole `.env`, which then wins over the copy; afterwards, edit the
file on the server. For a signing key of its own, delete `IDENTITY_PRIVATE_KEY_PEM` and
`IDENTITY_PRIVATE_KEY_FILE` (identity then creates one in the estate's own volume) and run
`bash deploy/scripts/apply-env.sh identity` in the estate's directory. Give it its own
`LANGSMITH_PROJECT` the same way, and for WhatsApp its own Meta test app pointed at
`https://superagent.<env>.aurexis.cc/v1/auth/whatsapp/webhook`.

`CORS_ALLOW_ORIGINS`, `SIS_CORS_ORIGINS` and the host ports come from the estate's profile,
so production's values in the copy do not apply.

### 4. Server capacity

Each estate is a full stack: PostgreSQL, Redis, etcd, MinIO, Milvus, Attu and the five
services, including the backend's embedding model. Three on one server need roughly three
times the memory, and no container has a memory limit: if dev or qc does not fit, the
kernel kills containers to free memory, and production's can be among them. Check before
the first deploy:

```sh
free -h && nproc && df -h /var/lib/docker && docker stats --no-stream
```

To move an estate to a server of its own later: set `DEPLOY_HOST` (and `DEPLOY_PUBLIC_IP`)
as variables of that GitHub environment, change its `public_ip` in `environments.json`,
re-render, and point its DNS records at the new server.

### 5. Data

Each estate starts empty: its own SIS, accounts and knowledge base. Load the showcase
school with *Actions → Seed Arabic showcase* for that environment, and upload the
knowledge-base documents through that estate's admin screen.

## Working on the server

Everything in [DEVOPS.md](../DEVOPS.md) applies to each estate, inside its own directory:
for example `cd /opt/superagent-qc && bash deploy/scripts/apply-env.sh backend`. Never run
compose for one estate from another estate's directory.

## Production specifics

Production hides Swagger, ReDoc and OpenAPI at both origins. dev and qc keep SIS's `/docs`
on their SIS host; the other services' API docs are behind the SSH tunnels. Production's old
`api.aurexis.cc` and `auth.aurexis.cc` hosts answer 404. Their certificates are kept for
rollback; remove their DNS records once nothing uses them. Update the Meta WhatsApp
webhook to the Identity path on the SuperAgent origin if it still names `auth.aurexis.cc`.

PostgreSQL, Redis, etcd, MinIO, Milvus and Attu have no public hostname in any estate.
They bind to loopback and are reached through the SSH tunnels in ENVIRONMENT_LINKS.md.

## Why GitHub Environments, not another tool

Building once and promoting the same release through stages that each have their own
approvers and cannot be skipped is what Azure DevOps calls environments with approvals and
checks, and Octopus Deploy calls lifecycles. GitHub Environments provide the same pieces
natively: approvers per environment, a deployment history, environment secrets and
branch/tag rules. No new server or service is needed. The alternatives cost more here:

- Kargo and Argo CD need Kubernetes, which this estate deliberately does not run (see
  DEVOPS.md).
- Octopus Deploy is a paid server of its own.
- Coolify and Dokku would replace the deploy scripts that already verify and roll back.

This repository adds only the glue: `environments.json` (the lifecycle),
`approval-policy.py` (its checks) and `promote.yml`.
