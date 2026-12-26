# Deploying Heimdall on Railway

Written 2026-12-26 from the code in this repository and Railway's public documentation. **Nothing has been deployed.** No step here has been run on Railway. Check the linked pages again when you do it: the platform changes.

## Services

One project with three services.

| Service    | What it is              | Public address                      |
| ---------- | ----------------------- | ----------------------------------- |
| `postgres` | Railway's PostgreSQL 16 | None                                |
| `api`      | `apps/api`, Python      | Yes: agents call it                 |
| `web`      | `apps/web`, Next.js     | Yes: people sign in and manage here |

The service names are used in the settings below.

- **postgres.** Heimdall is tested on PostgreSQL 16 only, so check the version you get. [Railway's image](https://github.com/railwayapp-templates/postgres-ssl) has a `:16` tag. It is private unless you add public access ([PostgreSQL](https://docs.railway.com/databases/postgresql)).
- **api.** Source: this repository, with the [root directory](https://docs.railway.com/deployments/monorepo) set to `apps/api`. Its `Dockerfile` is used.
- **web.** Source: this repository, with **no** root directory, because the website uses other packages and reads `content/`. Set `RAILWAY_DOCKERFILE_PATH=apps/web/Dockerfile` ([Dockerfiles](https://docs.railway.com/builds/dockerfiles)).

Choose the branch to deploy. Do not add `railway.json` or `railway.toml`: Railway calls [Config as Code](https://docs.railway.com/config-as-code/reference) deprecated. The settings here are made in the dashboard.

Give `api` and `web` each a public domain before the first real build of `web`, which needs both addresses.

## Settings of `api`

Mark every secret as a [sealed variable](https://docs.railway.com/variables). A sealed value cannot be read back, so keep your own copy.

| Setting                 | Value                          | Secret             |
| ----------------------- | ------------------------------ | ------------------ |
| `HEIMDALL_DATABASE_URL` | `${{postgres.DATABASE_URL}}`   | Yes                |
| `HEIMDALL_API_KEY`      | New random, 24 characters up   | Yes                |
| `HEIMDALL_WORKSPACE_ID` | A name, such as `server`       | No                 |
| `HEIMDALL_CAP_USD`      | Spending cap of that workspace | No                 |
| `OPENROUTER_API_KEY`    | Your OpenRouter key            | Yes                |
| `HEIMDALL_HOST`         | `::`                           | No                 |
| `PORT`                  | `8080`                         | No                 |
| `FORWARDED_ALLOW_IPS`   | `*` (see below)                | No                 |

The server does not start without the first five. `DATABASE_URL` is read when `HEIMDALL_DATABASE_URL` is unset, and `PORT` when `HEIMDALL_PORT` is unset; our own names win.

**Wrong keys.** After 30 wrong keys in a minute from one address, further wrong keys are answered late with 429. Valid keys are never held back. Behind Railway's proxy every caller looks like one address, so they share one count. `FORWARDED_ALLOW_IPS=*` makes the server take the address from the `X-Forwarded-For` header instead. [Railway staff say](https://station.railway.com/questions/need-authoritative-client-ip-proxy-tru-090eac86) the public edge replaces a caller-sent `X-Forwarded-For`. This is not a contractual guarantee, and `*.railway.internal` callers can forge it, so use `*` only when every service in the environment is yours and nothing else exposes the API. Set a limit on the OpenRouter key at OpenRouter too.

For sign-in and the workspace pages:

| Setting                         | Value                                       | Secret |
| ------------------------------- | ------------------------------------------- | ------ |
| `HEIMDALL_GOOGLE_CLIENT_ID`     | From Google                                 | No     |
| `HEIMDALL_GOOGLE_CLIENT_SECRET` | From Google                                 | Yes    |
| `HEIMDALL_PUBLIC_URL`           | The `web` address, `https://...`, no path   | No     |
| `HEIMDALL_OPERATOR_KEY`         | New random, 24 up, not the API key          | Yes    |
| `HEIMDALL_CONNECTION_SECRET`    | New random, 32 up. Needed to save own keys  | Yes    |

Keep `HEIMDALL_CONNECTION_SECRET` outside Railway too. There is no rotation: if it is lost or changed, saved provider keys cannot be read.

`HEIMDALL_API_KEY` belongs to the workspace named in `HEIMDALL_WORKSPACE_ID`. Changing it revokes the old one, and going back to an earlier value can stop the server from starting. Use the current value or a new one.

Optional. Leave unset unless you want what they do. All are described in the [API README](../apps/api/README.md#settings).

- `HEIMDALL_SIGN_UP_CAP_USD`: lets anyone with a Google address sign up **and spend your money**.
- `HEIMDALL_SMTP_HOST`, `HEIMDALL_SMTP_PORT`, `HEIMDALL_SMTP_USERNAME`, `HEIMDALL_SMTP_PASSWORD` (secret), `HEIMDALL_MAIL_FROM`: invitation emails. Railway allows [outbound SMTP only on Pro and above](https://docs.railway.com/reference/outbound-networking). Without email, you pass the link on yourself.
- `HEIMDALL_TASK_READER`, `HEIMDALL_TASK_READER_USD_PER_MILLION`, `HEIMDALL_TASK_READER_CHOICES`: send request text to a decision model, without removing secrets from it.
- A judge of finished answers: off unless all of `HEIMDALL_JUDGE=on`, `HEIMDALL_JUDGE_MODEL`, `HEIMDALL_JUDGE_USD_PER_MILLION`, `HEIMDALL_JUDGE_HOST`, `HEIMDALL_JUDGE_WORKSPACE_USD` and `HEIMDALL_JUDGE_SERVER_USD` are set. `HEIMDALL_JUDGE_PROVIDER_NAME`, `HEIMDALL_JUDGE_SAMPLE` and `HEIMDALL_JUDGE_CAP` have defaults. None is secret: it uses `OPENROUTER_API_KEY`. Each workspace must also turn it on, on its Settings page. It sends parts of requests and answers to the judge's host.
- `HEIMDALL_OWN_KEY_SPEND`, `HEIMDALL_WORKERS`, `HEIMDALL_REQUESTS_PER_MINUTE`, `HEIMDALL_CONCURRENT_REQUESTS`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` (or `GOOGLE_API_KEY`), the last three secret.

Each API process opens up to 10 database connections. Start with one worker and one replica.

## Settings of `web`

None is secret. Do not give `web` any of the keys above.

| Setting                   | Value                                        | Needed       |
| ------------------------- | -------------------------------------------- | ------------ |
| `RAILWAY_DOCKERFILE_PATH` | `apps/web/Dockerfile`                        | Build        |
| `HEIMDALL_API_URL`        | `http://${{api.RAILWAY_PRIVATE_DOMAIN}}:8080` | Build and run |
| `HEIMDALL_SITE_URL`       | `https://${{web.RAILWAY_PUBLIC_DOMAIN}}`     | Build and run |
| `HEIMDALL_AGENT_URL`      | `https://${{api.RAILWAY_PUBLIC_DOMAIN}}`     | Run          |
| `PORT`                    | `3000`                                       | Run          |

See [reference variables](https://docs.railway.com/variables/reference). Use your own domains in place of Railway's if you have them.

`HEIMDALL_API_URL` and `HEIMDALL_SITE_URL` are written into the built website, so **redeploy with a new build** after changing them. The Dockerfile declares them with `ARG`, which [Railway requires](https://docs.railway.com/builds/dockerfiles), and the build stops if `HEIMDALL_API_URL` is empty.

## Network

`web` reaches `api` over [private networking](https://docs.railway.com/networking/private-networking/how-it-works), which works while running, not while building. In environments made after 2025-10-16 the private names give IPv4 and IPv6; older ones give IPv6 only. `HEIMDALL_HOST=::` makes the API listen on both. The image's own default is `0.0.0.0`, IPv4 only. Neither has been tried on Railway.

## Health checks and shutdown

Railway checks a [health check path](https://docs.railway.com/deployments/healthchecks) only while deploying, on the port in `PORT`, and waits 300 seconds unless told otherwise. It does not watch the service afterwards: use an outside monitor for that.

| Service | Health check path |
| ------- | ----------------- |
| `api`   | `/readyz`         |
| `web`   | `/`               |

`/readyz` answers 503 if the database does not answer. `/healthz` says only that the API process is up.

By default Railway gives an old deployment [no time between the stop signal and the kill](https://docs.railway.com/deployments/reference). Set:

- `api`: `RAILWAY_DEPLOYMENT_DRAINING_SECONDS=75`. The server gives running calls 60 seconds. A call cut off counts its whole hold as spent until its real cost is found.
- `web`: `RAILWAY_DEPLOYMENT_DRAINING_SECONDS=30`.

## Database backups and a restore try

Nothing in this repository makes backups. In the `postgres` service's **Backups** tab, turn on the daily, weekly and monthly schedules (kept 6, 27 and 89 days). Some databases start with none ([volume backups](https://docs.railway.com/volumes/backups)). Wiping a volume deletes its backups, and they restore only within the same project and environment, so also keep a `pg_dump` elsewhere. That file holds personal data and encrypted keys.

Database upgrades run when the API starts and only go forward. **Take a manual backup before each new version.**

Try a restore before anyone depends on the service, without touching the live database:

1. Press **Create backup** (manual) in the Backups tab.
2. In that backup's menu choose **Restore into new service**, then **Deploy**. The copy has no public address.
3. In the copy, open a database shell and compare `SELECT count(*) FROM core.workspaces;` and `SELECT count(*) FROM core.requests;` with the live one.
4. Delete the copy. It is billed while it exists.

Restoring in place puts the data on a new volume and leaves the old one unmounted. Anything written after the backup is not in it.

## First sign-in

1. In Google Cloud, open **Google Auth Platform** and make a client of the type **Web application**. As its redirect address give `HEIMDALL_PUBLIC_URL` followed by `/auth/callback`. While the app is in testing, add your address as a test user.
2. Put the client ID and secret on `api`, and deploy `postgres`, then `api`, then `web`.
3. Make your workspace, with yourself as owner. Run this on your own computer, with your own values, and keep the key out of files:

   ```bash
   curl -X POST "https://<api address>/v1/operator/workspaces" \
     -H "Authorization: Bearer $HEIMDALL_OPERATOR_KEY" \
     -H 'content-type: application/json' \
     -d '{"name": "My team", "owner_email": "you@example.com", "cap_usd": "5"}'
   ```

4. Open the `web` address, then `/workspaces`, and press **Continue with Google** with that address. Only Gmail and Google Workspace addresses are accepted.
5. Create an API key, point an agent at the `api` address, and send one small request. Check it on the Requests page.

Real Google sign-in has never been tried: the tests use a stand-in.

## What has been checked, and what has not

- Checked without Docker, from a clean copy of the files the image takes: install, package build, website build, `next start` on `PORT`, pages that read `content/`, the stop signal.
- Only checked in CI (the `web-image` job of `ci.yml`): that the website image builds and answers. The `image` job of `api.yml` does the same for the API.
- Not checked anywhere: Railway itself, private networking, backups and restore, real Google sign-in, real email.

The website's legal pages say they are drafts that no lawyer has checked. Read them before outsiders sign up.
