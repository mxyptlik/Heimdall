# Start and test Heimdall with Git Bash on Windows

This guide covers the current TypeScript gateway, Next.js frontend, PostgreSQL container and the two SDKs. Commands are for **Git Bash**, not PowerShell or WSL. See [the environment reference](environment-variables.md) for the meaning of each setting.

## 1. Prerequisites and project directory

Install/start Docker Desktop with its Linux container engine. Use Node 24.11.1 and pnpm 11.19.0 for this repository. Python 3.10 or newer is needed only for the Python SDK.

```bash
cd /c/Users/User/Desktop/Heimdall
node --version
pnpm --version
docker version
pnpm install --frozen-lockfile
```

If pnpm is not installed, with the approved Node version installed:

```bash
npm install --global pnpm@11.19.0
```

If Docker reports that it cannot connect to its daemon, start Docker Desktop and wait for its engine to become available. A successful CLI version display alone does not prove its server is running.

## 2. Prepare local configuration

Preserve an existing `.env`:

```bash
test -f .env || cp .env.example .env
notepad.exe .env
```

For email/password testing without Google or live inference, use:

```dotenv
HEIMDALL_ENVIRONMENT=development
HEIMDALL_IDENTITY=disabled
HEIMDALL_PASSWORD_AUTH=true
HEIMDALL_EMAIL_DELIVERY=console
HEIMDALL_COOKIE_SECURE=false
HEIMDALL_JUDGE=unavailable
```

Generate the three independent local secrets below. The command fills missing/blank entries and preserves existing values; it does not print secrets. It also comments out unused optional overrides that older templates left blank, preventing an invalid compatibility profile or blank endpoint/model override. Run from the repository root:

```bash
node --input-type=module - <<'JS'
import { readFileSync, writeFileSync } from 'node:fs';
import { randomBytes } from 'node:crypto';

let contents = readFileSync('.env', 'utf8');
for (const name of [
  'HEIMDALL_JEV_MODEL',
  'HEIMDALL_OPENAI_BASE_URL',
  'HEIMDALL_COMPAT_POLICY_REF',
  'HEIMDALL_COMPAT_APPLICATION_PROFILE',
  'HEIMDALL_INSTANCE_ID',
]) {
  contents = contents.replace(new RegExp(`^${name}=[ \\t]*\\r?$`, 'gm'), `# ${name}=`);
}
for (const name of [
  'HEIMDALL_AUTH_CHALLENGE_SECRET',
  'HEIMDALL_CONNECTION_SECRET_MATERIAL',
  'HEIMDALL_PREPARED_TOKEN_SECRET',
]) {
  const line = new RegExp(`^${name}=([^\\r\\n]*)`, 'm');
  const existing = contents.match(line);
  if (existing && existing[1].trim()) continue;
  const replacement = `${name}=${randomBytes(48).toString('base64')}`;
  contents = existing
    ? contents.replace(line, replacement)
    : `${contents.replace(/\s*$/, '')}\n${replacement}\n`;
}
writeFileSync('.env', contents, 'utf8');
console.log('Local configuration prepared; existing secrets preserved.');
JS
```

The auth secret enables OTP challenge protection; the connection secret enables encrypted credential storage; the prepared-token secret enables signed prepared routes. Generating these does not enable live model inference.

### Google sign-in

If your Google web application OAuth client is ready, set these in `.env`:

```dotenv
HEIMDALL_IDENTITY=oidc
HEIMDALL_OIDC_ISSUER=https://accounts.google.com
HEIMDALL_OIDC_CLIENT_ID=your-client-id
HEIMDALL_OIDC_CLIENT_SECRET=your-client-secret
HEIMDALL_OIDC_REDIRECT_URI=http://localhost:3000/console/v1/auth/callback
HEIMDALL_OIDC_CALLBACK_URI=http://localhost:3000/console/v1/auth/callback
```

Register **`http://localhost:3000/console/v1/auth/callback`** as the Google client's Authorized redirect URI. The browser callback goes through Next.js to the gateway. The port-8080 address in an older template was inconsistent with this browser callback. The URI must exactly match the authorized address; see [Google's web-server OAuth documentation](https://developers.google.com/identity/protocols/oauth2/web-server). If the Google consent app is in testing, ensure your account is an allowed test user.

## 3. Terminal A: PostgreSQL and backend

```bash
cd /c/Users/User/Desktop/Heimdall
docker compose --env-file .env config --quiet
docker compose --env-file .env up -d --build postgres gateway
docker compose ps
curl --fail-with-body http://127.0.0.1:8080/health/live
curl --fail-with-body http://127.0.0.1:8080/health/ready
```

The gateway image builds the backend and Compose enables automatic database migration for this local stack. The first build can take time. Inspect failures with:

```bash
docker compose logs --tail=100 postgres gateway
```

The host ports are frontend `3000`, gateway `8080`, and PostgreSQL `55432`. PostgreSQL's container port is `5432`. You do not need another host-installed PostgreSQL service for this setup.

`HEIMDALL_JUDGE=unavailable` explicitly runs without Jev. Readiness can expose degraded classifier status; it does not demonstrate successful live inference.

## 4. Terminal B: frontend

Open a second Git Bash window:

```bash
cd /c/Users/User/Desktop/Heimdall
export HEIMDALL_CONSOLE_API_URL='http://127.0.0.1:8080'
export NEXT_PUBLIC_HEIMDALL_BASE_URL='http://127.0.0.1:8080'
pnpm --filter @heimdall/web dev
```

Open **http://localhost:3000**. Keep this terminal running. The URL variables are exported in this terminal because Next.js does not automatically read the repository-root `.env` for the web workspace. They can alternatively be placed in ignored `apps/web/.env.local`.

For a production-mode frontend rehearsal, stop the dev process with Ctrl+C, then use the same exported variables:

```bash
pnpm --filter @heimdall/web build
pnpm --filter @heimdall/web start
```

## 5. Terminal C: OTP logs and manual checks

```bash
cd /c/Users/User/Desktop/Heimdall
docker compose logs -f gateway
```

Verification/recovery codes are deliberately logged because `HEIMDALL_EMAIL_DELIVERY=console`. This is temporary development delivery; no email is sent. Do not share logs containing codes.

Suggested checks:

1. Open the signup page, enter name, email and password, and submit. Use the founder bootstrap email `favoursam49@gmail.com` initially. Other emails require whitelist admission while registration is invite-only.
2. Enter the verification code shown in the gateway logs. Confirm you reach the authenticated console.
3. Sign out, then sign in with the password. Test a wrong password too.
4. Request password recovery, take the code from the logs, set a new password, and confirm that the old password fails and the new one succeeds.
5. If Google is enabled, sign out and exercise Google login. Provider identities are not automatically merged with password accounts merely because the email text matches; automatic linking is deliberately refused.
6. Visit workspaces, applications, API keys, models, policies, usage and support. Confirm permissions and validation behavior as well as success cases. Use platform administration to manage admission and feature flags.
7. Create an application/key using the console where available; copy the key when it is shown and test it from a private client script.

The runtime configuration supports platform bootstrap for a verified founder identity. This guide is not evidence that the complete database-backed auth lifecycle or a real Google callback has been exercised on your machine.

### Development example seed

The following command creates the local example tenant/policy, fixture catalog and an API key. It is separate from signing up your real console account:

```bash
docker compose exec gateway node apps/gateway/dist/main.js bootstrap-example
```

The key is printed once. The example policy is `pol_example00001`; its catalog is synthetic. It can exercise fixture/degraded routing, but cannot prove real-provider invocation.

## 6. Python SDK testing

In another Git Bash terminal:

```bash
cd /c/Users/User/Desktop/Heimdall
py -m venv .venv-sdk
source .venv-sdk/Scripts/activate
python -m pip install --upgrade pip
python -m pip install -e ./sdk/python
python -m unittest discover -s sdk/python/tests -v
```

The tests use their own local HTTP server. They verify SDK behavior without making paid inference calls. Read [the Python SDK guide](../sdk/python/README.md).

To call the running gateway, load the Heimdall key without putting it directly into Bash command history:

```bash
export HEIMDALL_BASE_URL='http://127.0.0.1:8080'
read -r -s -p 'Heimdall API key: ' HEIMDALL_API_KEY
printf '\n'
export HEIMDALL_API_KEY
```

For the example seed, this performs a route request, not a paid model invocation:

```bash
python - <<'PY'
import os
from heimdall_sdk import create_client

client = create_client(os.environ['HEIMDALL_BASE_URL'], os.environ['HEIMDALL_API_KEY'])
result = client.route({
    'applicationProfile': 'coding-agent',
    'policyRef': 'pol_example00001',
    'messages': [{
        'role': 'user',
        'content': [{'type': 'text', 'text': 'Explain a small Python function.'}],
    }],
})
if result.ok:
    print(result.value)
else:
    print(result.code, result.status, result.retryable)
PY
```

Use your own published policy reference when testing your actual console application. A typed refusal is a useful diagnostic; do not treat it as a successful selection.

## 7. TypeScript SDK testing and packaging

Build the SDK and its dependency, run its focused tests, and create local tarballs:

```bash
cd /c/Users/User/Desktop/Heimdall
pnpm exec tsc -b sdk/typescript/tsconfig.json
pnpm --filter @heimdall/sdk test
pnpm --filter @heimdall/contracts pack
pnpm --filter @heimdall/sdk pack
```

The packing commands print the artifact locations. Both packages are needed: the SDK depends on `@heimdall/contracts`. Install those tarballs into a separate consumer project using their absolute paths:

```bash
npm install '/absolute/path/to/contracts.tgz' '/absolute/path/to/sdk.tgz'
```

Replace those two illustrative paths with the actual output paths. The TypeScript import is `createHeimdallClient` from `@heimdall/sdk/client`; see [the TypeScript guide](../sdk/typescript/README.md). Packages are not currently available from the public registry just because tarballs can be built.

## 8. Python build and registry publishing

Building locally is available now:

```bash
cd /c/Users/User/Desktop/Heimdall
py -m pip install --upgrade build twine
py -m build ./sdk/python --outdir ./sdk/python/dist
py -m twine check ./sdk/python/dist/*
```

Inspect the wheel/sdist and install the wheel in a fresh environment before publishing. The project metadata currently declares Apache-2.0 and a repository URL; reconcile those with the founder's actual license decision and actual repository before release. The metadata declaration alone is not the reserved license decision.

**Publication is a separate release step.** Current distribution rules require the founder's license decision and release authorization. Once these are recorded, use TestPyPI first:

```bash
py -m twine upload --repository testpypi ./sdk/python/dist/*
```

Enter the TestPyPI API token when prompted. Then test from a fresh virtual environment:

```bash
python -m pip install --index-url https://test.pypi.org/simple/ --no-deps heimdall-sdk==1.0.0
```

Replace the version with the version actually published. TestPyPI and PyPI are separate services/accounts. After verification and production release approval:

```bash
py -m twine upload ./sdk/python/dist/*
```

The package name must be available or owned by the publishing account. Uploaded versions cannot simply be overwritten; update versions for new releases. See [the official Python packaging tutorial](https://packaging.python.org/en/latest/tutorials/packaging-projects/).

## 9. npm publishing

Node/TypeScript packages go to **npm**, and Python packages go to **PyPI**. Wix is a site/application platform; a Wix-specific app would be a separate integration.

Before npm publishing:

1. Confirm ownership of the `@heimdall` scope or choose an owned scope and update package names/imports.
2. Record the project license and correct repository/author metadata.
3. Assign deliberate release versions; contracts currently use `0.0.0`, SDK `1.0.0`.
4. Remove `private: true` only from packages approved for publication.
5. Pack with pnpm so workspace dependencies become concrete versions, inspect the contracts artifact as well as the SDK, and test both in a fresh consumer project.
6. Publish contracts first, then the SDK whose packed dependency points to that published contracts version.

After those checks and authorization, login and publish the verified tarballs:

```bash
npm login
npm publish '/absolute/path/to/contracts.tgz' --access public
npm publish '/absolute/path/to/sdk.tgz' --access public
```

Use the real tarball paths. Follow npm's account authentication requirements. Public scoped packages require `--access public`; see [npm's publishing guide](https://docs.npmjs.com/creating-and-publishing-scoped-public-packages/). The DSH connector remains private and is not part of this SDK publication step. More packaging evidence and gates: [distribution notes](distribution/README.md).

## 10. Updates, restarts and shutdown

Load changed gateway environment values by recreating its container:

```bash
docker compose --env-file .env up -d --force-recreate gateway
```

For code changes, rebuild:

```bash
docker compose --env-file .env up -d --build gateway
```

Stop the frontend and log follower with Ctrl+C in their terminals. Stop containers while preserving the database volume:

```bash
docker compose down
```

For the next run:

```bash
docker compose --env-file .env up -d postgres gateway
```

Start the frontend again using section 4. `docker compose down -v` deletes volumes and is not needed for normal shutdown.

## 11. Common setup failures

- **Invalid compatibility profile:** comment out a blank `HEIMDALL_COMPAT_APPLICATION_PROFILE=` line, or set one of its three supported values.
- **Missing auth challenge secret:** run the local secret generator in section 2; keep password auth enabled.
- **Google redirect mismatch:** use port `3000` in both callback settings and register the exact callback in Google Cloud.
- **Database authentication fails after password change:** the named volume retains the original database credentials. Restore the correct password or deliberately change it in PostgreSQL; restarting does not reinitialize the database.
- **Gateway cannot reach a host model server:** container `localhost` is the gateway container. Use `host.docker.internal` for a server on the Windows host and confirm its listening address allows that connection.
- **Port already in use:** inspect the existing service instead of starting another copy. Host ports are specified in Compose; frontend scripts use `3000`.
- **Application console works but invocation fails:** check real catalog/policy/provider readiness. A key or fixture model does not establish live inference capability. Native Anthropic is not currently wired; use a configured OpenRouter model instead.
- **Playground streaming fails across origins:** the public URL changes browser CSP allowance, not gateway CORS. Verify the actual streaming/auth path; successful ordinary console calls do not prove direct streaming works.

No live Docker startup, Google authentication or paid inference is claimed by this guide. It describes the checked-in setup and its known limitations.
