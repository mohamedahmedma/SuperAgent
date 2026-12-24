# Environment access directory

Generated from `deploy/environments.json` by `deploy/scripts/render-environments.py`.
These are the configured addresses: an estate answers on them once its DNS records
exist and its first deploy has run.

A release moves dev → qc → production; see [ENVIRONMENTS.md](ENVIRONMENTS.md). Every
estate has its own data, keys, containers, networks and host ports, and publishes the
same two hosts as production with its own name after the first label.

## dev

Takes every release built from `main`, automatically.

| Service | Address |
| --- | --- |
| superagent | [https://superagent.dev.aurexis.cc/](https://superagent.dev.aurexis.cc/) |
| sis | [https://sis.dev.aurexis.cc/ui/](https://sis.dev.aurexis.cc/ui/) |

Search engines are asked not to index it (`X-Robots-Tag: noindex`).
Everything else binds to loopback on the server; reach it through an SSH tunnel:

| Service | Server port | After the tunnel |
| --- | --- | --- |
| PostgreSQL | 15432 | `127.0.0.1:15432` |
| Redis | 16379 | `127.0.0.1:16379` |
| Milvus | 29530 | `127.0.0.1:29530` |
| Attu (Milvus console) | 18081 | http://127.0.0.1:18081/ |
| MinIO console | 19001 | http://127.0.0.1:19001/ |
| Backend API docs | 18000 | http://127.0.0.1:18000/docs |
| Identity API docs | 18200 | http://127.0.0.1:18200/docs |
| Records API docs | 18100 | http://127.0.0.1:18100/docs |

```sh
ssh -N -L 15432:127.0.0.1:15432 -L 16379:127.0.0.1:16379 -L 29530:127.0.0.1:29530 -L 18081:127.0.0.1:18081 -L 19001:127.0.0.1:19001 -L 18000:127.0.0.1:18000 -L 18200:127.0.0.1:18200 -L 18100:127.0.0.1:18100 root@13.140.153.131
```
Use this estate's own credentials, from `/opt/superagent-dev/.env` on the server.

## qc

Takes a release from dev once a qc reviewer approves its promotion.

| Service | Address |
| --- | --- |
| superagent | [https://superagent.qc.aurexis.cc/](https://superagent.qc.aurexis.cc/) |
| sis | [https://sis.qc.aurexis.cc/ui/](https://sis.qc.aurexis.cc/ui/) |

Search engines are asked not to index it (`X-Robots-Tag: noindex`).
Everything else binds to loopback on the server; reach it through an SSH tunnel:

| Service | Server port | After the tunnel |
| --- | --- | --- |
| PostgreSQL | 25432 | `127.0.0.1:25432` |
| Redis | 26379 | `127.0.0.1:26379` |
| Milvus | 39530 | `127.0.0.1:39530` |
| Attu (Milvus console) | 28081 | http://127.0.0.1:28081/ |
| MinIO console | 29001 | http://127.0.0.1:29001/ |
| Backend API docs | 28000 | http://127.0.0.1:28000/docs |
| Identity API docs | 28200 | http://127.0.0.1:28200/docs |
| Records API docs | 28100 | http://127.0.0.1:28100/docs |

```sh
ssh -N -L 25432:127.0.0.1:25432 -L 26379:127.0.0.1:26379 -L 39530:127.0.0.1:39530 -L 28081:127.0.0.1:28081 -L 29001:127.0.0.1:29001 -L 28000:127.0.0.1:28000 -L 28200:127.0.0.1:28200 -L 28100:127.0.0.1:28100 root@13.140.153.131
```
Use this estate's own credentials, from `/opt/superagent-qc/.env` on the server.

## production

Takes a release from qc once a production reviewer approves its promotion.

| Service | Address |
| --- | --- |
| superagent | [https://superagent.aurexis.cc/](https://superagent.aurexis.cc/) |
| sis | [https://sis.aurexis.cc/ui/](https://sis.aurexis.cc/ui/) |

Only these two application hosts are published. Swagger routes return 404.
Authentication remains available at the SuperAgent origin under /v1/.
Old api/auth hosts return 404 after migration; remove their DNS A/AAAA records after verification.
