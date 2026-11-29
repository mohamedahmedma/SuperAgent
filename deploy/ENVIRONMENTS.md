# Deployment environments

The configured addresses and SSH tunnels are in [ENVIRONMENT_LINKS.md](ENVIRONMENT_LINKS.md).
They become usable only after DNS, credentials and deployment have been configured.
The source of truth is `deploy/environments.json`. Regenerate profiles, Nginx routes
and links with `python deploy/scripts/render-environments.py`.

## Pipeli## Pipeline

GitHub deploys **only Production**. A push to `main` (or a manual run on `main`)
runs CI, publishes changed images, freezes a release manifest and then waits at
*Stage 3 - Deploy production (approval required)* for a `Production` reviewer to
press **Review deployments → Approve and deploy**. That is the only approval, and
GitHub notifies the environment reviewers when a run is waiting for it.

A frozen manifest combines new images for changed services and the exact image
versions from the last successful production manifest for unchanged services.
Missing or expired baseline artifacts rebuild every service rather than fall back
to a mutable tag. The `production-deployed` tag advances only after production
succeeds.

Dev and test are **not** GitHub environments and are not deployed by GitHub
Actions. Their profiles (`deploy/environments/dev.env`, `test.env`) and Nginx
routes stay in the repo for local or manual use only:

| Environment | Server directory | Compose project | Deployed by |
| --- | --- | --- | --- |
| production | `/opt/superagent` | `superagent` | GitHub Actions, after Production approval |
| dev | `/opt/superagent-dev` | `superagent-dev` | Manual / local only |
| test | `/opt/superagent-test` | `superagent-test` | Manual / local only |

## GitHub configuration

Only the existing `Production` environment is used; keep its required reviewers.
The workflow fails before building if `Production` loses its reviewers.

| Secret | Purpose |
| --- | --- |
| `DEPLOY_PASSWORD` | SSH credential for the server. |
| `PROD_ENV_FILE` | Production bootstrap `.env`, used only if the server file is absent. |
| `LETSENCRYPT_EMAIL` | Certificate-registration email. |
| `DEPLOY_KNOWN_HOSTS` | Optional verified OpenSSH server key(s); otherwise keyscan is used. |

d production migration

`dns-records.csv` lists all 22 A records for Namecheap. Update only these records;
preserve MX/TXT and unrelated hosts. Existing A/AAAA records for a selected host
must agree with its server, and IPv6 records require that server's working IPv6.
The selected environment's DNS is checked before issuing certificates.

Production publishes only `superagent.aurexis.cc` and `sis.aurexis.cc`.
SIS moves from `superagent.aurexis.cc/ui/` to `sis.aurexis.cc/ui/`; it has its own
API origin. SuperAgent `/v1/` becomes the Identity route rather than the SIS route.
Update bookmarks and any external integration using the old routing. Update the
Meta WhatsApp webhook URL to the Identity webhook path at the SuperAgent origin
before retiring `auth.aurexis.cc` if the current integration uses that hostname.

After the new production UI and SIS pass verification, the deployment replaces
old `api` and `auth` vhosts with refusal responses. Their TLS certificates are kept
for rollback; remove their DNS A/AAAA records in Namecheap after confirming the
new integration routes work. No other host is removed.

Production hides Swagger, ReDoc and OpenAPI at both public origins. Necessary
application APIs remain behind the two origins. PostgreSQL, Redis, etcd, MinIO,
Milvus and Attu have no production public hostname in this configuration.

## Verification and rollback

CI checks generated topology and shell syntax alongside the existing application
suite. Deploy pulls the frozen manifest's application images before recreating them, reconciles and
authenticates PostgreSQL using the existing `apply-env.sh`, waits for application
health and backend readiness, then proves the running images match each service version in the accepted manifest.
It installs certificates and Nginx only after application health succeeds.
The server and the GitHub runner both check public URLs; management hosts must
refuse unauthenticated requests. These checks do not substitute for an operator
testing the complete authenticated administration and WhatsApp flows.

On an application release failure, the previous image manifest is restored and
the prior applications are recreated. Database migrations are not automatically
reversed: keep database backups before releases with incompatible schema changes.
The previous Nginx configuration is backed up under `/var/backups/superagent-nginx`.
Nginx changes from concurrent environment releases are serialized on the server.
An outside-server verification failure marks the workflow failed and requires
operator diagnosis; it does not automatically rewind database state.
