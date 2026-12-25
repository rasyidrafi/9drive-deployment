# 9Drive production releases

> **First media-worker release:** `20270102000000_media` renames the worker registry from `ai_workers` to `workers`. There is no compatibility view. Use a fresh database or a coordinated maintenance cutover with a verified pre-migration backup. Do **not** use automatic image-only rollback across this migration: stop writers and restore the matching database and images together. Normal image-only release automation is for subsequent schema-compatible releases.

`deploy.sh` releases the backend, frontend and built-in media and compression
workers from the `9drive` gitlink in a clean deployment checkout. It uses this
repository’s root `docker-compose.yml` against an **existing** Compose project.
It will not bootstrap a new stack: it requires one healthy MySQL container and
one running backend and frontend to which it can roll back. The existing and new
backend and frontend services must publish the standard loopback ports
(`127.0.0.1:4000` and `127.0.0.1:5173`). A running media worker or compression
worker is rollback-safe when present; a stack without either is upgraded and
each newly introduced worker is removed again on rollback independently.

## Local operation

Use a dedicated, clean checkout of the reviewed deployment commit, initialized
with `git submodule update --init 9drive`. Do not build from a dev checkout:
even ignored files in `9drive` cause rejection, since Docker could otherwise
use them as build inputs. Use Linux with Bash, Git, GNU coreutils, `flock`,
`curl`, and a modern system-installed `docker compose` plugin. The script targets only
the local daemon at `/var/run/docker.sock` and uses an isolated Docker client
configuration. Base images must be available without private registry login.

From the repository root, for example:

```sh
ops/release/deploy.sh --project 9drive-deployment \
  --state-dir /srv/9drive/release-state \
  --env-file /srv/9drive/config/production.env
```

Set `--project` to the name of the **current** project (see `docker compose ls`),
not the name of a fresh checkout directory. `--env-file` defaults to this
checkout’s `.env` for local use, but an external file is recommended. It must be
a regular file owned by the invoking account, mode `0600` or `0400`. Never commit
it. Keep the state directory outside all checkouts on local storage, owned by
the invoking account with mode `0700`. Use the **same project and state directory
for every deployment to that stack**, regardless of checkout. The lock does not
cover direct Docker/Compose work; do not manually change containers or prune
images concurrently with a release. Do not edit the checkout or env file during
a release. Optionally pass `--expected-sha` to require a specific deployment commit.

The script tags the running image IDs (including each worker image that is
running), builds all candidates without replacing running containers, then
recreates backend and checks HTTP 200 on `/ready`. It recreates the built-in
media worker and compression worker next, in that order, and frontend only
after backend readiness, then checks the frontend HTML app shell over loopback.
It also checks `/api/ready` through frontend nginx so an HTML fallback cannot
pass as a working API. It verifies the running image IDs of all four services
and the original MySQL container. On failure after recreation starts it uses the
retained original images for any touched app services (restoring existing
workers or removing a newly introduced media or compression worker when the
baseline had none), verifies them, and exits nonzero even if rollback works. An existing pre-`/ready` backend is accepted only if `/ready` is HTTP 404
and `/health` is HTTP 200. That exception also applies to its rollback; **a new
backend must always pass `/ready`**. Ingress and browser behavior are not tested
by these local probes. Expect brief app downtime during container replacement.

**Image rollback does not roll back runtime configuration, data, or migrations.**
The script does not take database backups, restore data, run `compose down`, or
recreate MySQL. The backend image runs its normal startup migrations; only roll
out schema changes that are backward-compatible with the previous app images.
Review Compose and env changes separately so the old images can still run with
the current configuration. Docker and Compose command output is suppressed to
avoid printing credential values, including on malformed input. Diagnose
failures privately on the host; do not paste rendered Compose config or raw
container inspection/log output into public CI logs.

## Optional GitHub Actions CD

Do not enable this workflow until the repository, runner, and environment meet
all of the following requirements:

1. Protect `main` with reviewed changes, including changes to GitHub workflows,
   the root Compose definition, and gitlinks. Make `main` the default branch.
   Treat merges that update the app gitlink as permission to run that app’s
   build and container code on production.
2. Create a dedicated Linux self-hosted runner in group `9drive-production`
   with custom label `9drive-production`. Restrict group access to this repo and
   the selected workflow `OWNER/REPO/.github/workflows/deploy.yml@refs/heads/main`.
   **Labels are not a security boundary.** Do not enable production CD if your
   GitHub plan or repo setup cannot keep PRs and other untrusted workflows off
   this runner. Never use it for PR CI, or share its host, Docker daemon, user,
   or workspace with any runner that executes untrusted code. Access to Docker
   is effectively host administrator access.
3. Pre-create the `production` environment. Restrict deployments to the `main`
   branch only (no tags), configure required trusted reviewers and prevent
   self-review/bypass where available. Do not enable if environment protection
   is unavailable. Approvals can still apply to auto-triggered jobs.
4. Provision the env file and state directory on the runner host, outside its
   checkout and workspace, using the runner account and the modes above. Keep
   the env file in a private parent directory. Set these **Actions configuration
   variables in the `production` environment** (paths and a project name, not credentials):

   | Configuration variable | Example |
   | --- | --- |
   | `NINE_DRIVE_ENV_FILE` | `/srv/9drive/config/production.env` |
   | `NINE_DRIVE_STATE_DIR` | `/srv/9drive/release-state` |
   | `NINE_DRIVE_COMPOSE_PROJECT` | `9drive-deployment` |

5. Set the **repository** Actions variable `NINE_DRIVE_DEPLOY_ENABLED=true`
   to allow manual dispatch from `main`. Also set the **repository** variable
   `NINE_DRIVE_AUTO_DEPLOY=true` to opt into deployment after a successful
   `Deployment CI` run triggered by a push to this repository’s `main`. Leaving
   the second variable unset keeps manual dispatch only. Manual dispatch does
   not assert prior CI success; environment reviewers should verify it.

Both paths check out current `main` and its pinned app submodule only after the
runner receives the approved job. The run refuses to deploy if that checkout
does not match the CI or dispatch SHA; a newer push does not inherit an older
CI result. The workflow uses a read-only repository token, does not retain
checkout credentials, and consumes no artifacts or caches from the upstream
workflow. The env file is read by Compose directly from disk and is never
passed as a GitHub secret or copied into the workspace.

## Interrupted release or unhealthy rollback

A surviving `<project>.pending` symlink blocks subsequent deployments. It
points to private release state containing `baseline` (the original image and
MySQL container IDs, including any media or compression worker image IDs) and
`rollback.yml` (the original app image tags, plus original worker tags when
present). A hard kill, daemon outage, or incompatible migration can prevent
automatic recovery.
Disable Actions deployment while investigating, confirm there is no active
release, and acquire the same host lock before operator intervention. Keep the
checkout and env file used by the interrupted release available. Inspect the
baseline and ensure the rollback tags still resolve to those exact image IDs.

If appropriate, use the original release’s root Compose config plus the
retained rollback override to restore affected app services, backend first:

```sh
exec 9>>"$state_dir/$project.lock"
flock -n 9 || exit 1
docker --host unix:///var/run/docker.sock compose --project-name "$project" --env-file "$env_file" \
  -f "$checkout/docker-compose.yml" -f "$state_dir/$project.pending/rollback.yml" \
  up --detach --no-deps --force-recreate --no-build --pull never backend
```

Use a local Docker CLI context and no inherited Compose/app overrides for
operator recovery, just as the script does. Verify backend `/ready` (or `/health`
for a confirmed legacy backend); restore `media-worker` and `compression-worker`
when they were present in the baseline (or remove them when they were not), and
repeat for `frontend` if needed and verify its app shell. Confirm the original
MySQL container is still healthy and all restored services use the expected
image IDs. Remove the pending symlink only once the project is back in a known
good state; keep the recorded baseline if investigation is ongoing. If all app images were restored but readiness is failing, investigate
migration compatibility; do not assume rolling back an image reverts a schema.
Old and candidate image tags are retained for recovery. Manage their retention
outside deployment, only after confirming which tags and images remain in use.

## Tests

```sh
bash -n ops/release/deploy.sh
python3 ops/release/test_release.py -v
```

Tests create temporary repositories and run with stub Docker and curl binaries;
they do not read the project `.env` or touch the real Docker daemon. The
simulation covers release, failure and rollback for both the media and
compression workers, including a baseline without either worker.
