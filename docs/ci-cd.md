# CI and releases

GitHub runs the checks. Nothing is deployed yet, because no hosting has been chosen.

## What runs when

| Event                                      | `api` workflow                      | `ci` workflow |
| ------------------------------------------ | ----------------------------------- | ------------- |
| Pull request (a new push cancels old runs) | Checks and image test               | All jobs      |
| Push to `master`                           | Checks and image test               | All jobs      |
| Tag `api-v1.2.3`                           | Checks, image test, then publish    | Does not run  |
| Manual run                                 | Same; publishes only if you tick it | All jobs      |

A push to another branch runs nothing until it has a pull request. A draft is enough. You can also start a run by hand: Actions, pick the workflow, Run workflow.

**`api`** ([api.yml](../.github/workflows/api.yml)) covers the Python gateway:

- `api`: formatting, types, the wheel's contents, and all tests against PostgreSQL. The tests stay in one job, so a new test file is always included.
- `image`: builds [the Dockerfile](../apps/api/Dockerfile), starts it with an empty PostgreSQL and checks `/healthz` and the migrations. The provider key is fake and its address is a closed port, so no provider is called.
- `publish`: pushes the image that was just tested. It needs both jobs above to pass.

**`ci`** ([ci.yml](../.github/workflows/ci.yml)) covers the rest:

- `build`: the TypeScript packages and the web console.
- `sdk-python`: the Python SDK.
- `e2e`: the DeepSeek connector on Linux and Windows, against a fixed commit of its public repository.

[Dependabot](../.github/dependabot.yml) opens at most one pull request a month each for GitHub Actions, Python packages and the image's base. npm packages are left out while the TypeScript gateway is only a reference.

## Release the gateway

1. Set the new `version` in `apps/api/pyproject.toml`, run `uv lock` in `apps/api`, and merge both files to `master`.
2. Wait for the `api` workflow to pass on `master`.
3. Tag that commit with the same version and push the tag:

   ```powershell
   git tag api-v0.1.0
   git push origin api-v0.1.0
   ```

The image appears as `ghcr.io/<owner>/heimdall-api:0.1.0`. The run stops if the tag and the version differ, or if that version is already published. A manual publish is named `sha-` plus the commit instead.

To undo a release, run the previous version's image. Migrations only go forward: an older image does not remove newer tables, so check that it still works with them first.

## Try the image locally

With Docker running, from the repository root in Git Bash:

```bash
docker build -t heimdall-api apps/api
bash scripts/smoke-api-image.sh heimdall-api
```

## Set up in GitHub

No secrets are needed: publishing uses the token GitHub gives each run.

1. **Settings, Rules:** protect `master`. Require a pull request and the checks `api`, `image`, `build` and `sdk-python`, each once it has passed. Leave out `e2e`, which fails: on Linux the job never builds the DeepSeek code it needs, and on Windows the test cannot match its template file.
2. **Settings, Rules:** let only yourself create, move or delete `api-v*` tags. A tag publishes an image.
3. **Settings, Actions, General:** set the default workflow permission to read-only.
4. **Settings, Advanced Security:** turn on Dependabot alerts and secret scanning.
5. **After the first publish:** open the package's settings and check whether it is public or private.

## When hosting is chosen

Add a `deploy` job at the end of `api.yml` with `needs: publish`. The host must provide:

- PostgreSQL 16, and the settings listed in the [gateway README](../apps/api/README.md) from its own secret store, never from this repository.
- At least 75 seconds between asking the container to stop and killing it, so running calls can finish. Docker's default is 10.
- A check beyond `/healthz`, which says only that the server is up, not that the database is reachable.
- An x86-64 machine. The image is not built for ARM.
