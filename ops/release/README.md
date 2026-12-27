# Production releases

> **First media-worker release:** `20270102000000_media` renames the worker registry from `ai_workers` to `workers`. There is no compatibility view. Use a fresh database or a coordinated maintenance cutover with a verified pre-migration backup. Do **not** use automatic image-only rollback across this migration: stop writers and restore the matching database and images together. Normal image-only release automation is for subsequent schema-compatible releases.

## Prerequisites

`deploy.sh` updates an **existing** Compose project with healthy MySQL and running backend/frontend on `127.0.0.1:4000` and `:5173`. It manages those app services, the three local executors, and both [rendition coordinators](../../docs/media/renditions.md).

- Use a dedicated, clean Linux checkout with `git submodule update --init 9drive`. Even ignored files inside the submodule block deployment. Install Python 3, Bash, Git, GNU coreutils, flock, curl, Python 3 and Docker Engine 25+ and Compose 2.20.2+ with BuildKit. The script uses `/var/run/docker.sock` and an isolated client config; base images must be publicly accessible.
- Use the existing project name (`docker compose ls`) and a fixed local state directory outside all checkouts. The invoking user must own the directory (0700) and env file (0600 or 0400). Do not change files, run Compose manually or prune images during release.
- Back up MySQL first. Image rollback **does not restore configuration, data or migrations**. Check that previous images support the new schema and environment. Never publish environment, inspection or rendered Compose output.

From the repository root, for example:

```sh
ops/release/deploy.sh --project 9drive-deployment \
  --state-dir /srv/9drive/release-state \
  --env-file /srv/9drive/config/production.env
```

Optionally pin the deployment commit with `--expected-sha`. The script saves image IDs, builds backend, frontend, the shared core worker image and, for local execution, the separate processing worker image, then checks `/ready` before workers and frontend. A container stays up only if its image ID and Compose configuration hash match. Replacing the backend also refreshes frontend nginx DNS. For targeted manual builds, `media-worker` builds the shared worker image and `processing-worker` builds its own image. The script verifies HTML, proxied `/api/ready`, image IDs and the original MySQL container. Expect brief downtime. A failed rollout restores touched images or removes newly introduced workers and exits nonzero even after successful recovery. Verify ingress and browser access separately.

The resolved Compose backend `WORKER_MODE` selects `hybrid` (default), `builtin-only`, or `external-only`. The first two run the three local executors; external-only removes them while retaining both rendition coordinators. Before transitioning to external-only, the operator must verify external workers are online, authorized, capable and routed for every required task, including preview and downstream dependencies; verify end-to-end artifacts and separately disable unwanted managed cloud processing. A successful backend `/ready` alone is not this confirmation. Only after those checks, explicitly pass `--confirm-external-ready` to the release command. Automated releases without that flag refuse the transition; perform the confirmed transition manually. A failed release restores the prior backend worker mode and prior executor and coordinator images/presence; other configuration and database changes are not reverted.

The native v2 worker cutover is not compatible with v1-only backend images or worker configuration. Drain leases and stop writers; take a verified database backup and plan a coordinated release of backend, frontend and all workers. Do not rely on image-only rollback across this boundary: the current Compose configuration points workers at v2. Restore a matching deployment configuration, images and database together under the recovery procedure if rollback is required.

## Optional GitHub Actions deployment

1. Protect `main` and review changes to workflows, Compose and the app pin. Create a `production` environment restricted to `main` with trusted reviewers and no self-approval or bypass.
2. Restrict the dedicated Linux runner group `9drive-production` to this repo and `OWNER/REPO/.github/workflows/deploy.yml@refs/heads/main`. Apply the same runner label. Labels alone do not isolate jobs. Never share the host, daemon or workspace with PRs or untrusted code. Leave deployment off if these protections are unavailable.
3. Provision the private files outside the runner workspace. Set `NINE_DRIVE_ENV_FILE`, `NINE_DRIVE_STATE_DIR` and `NINE_DRIVE_COMPOSE_PROJECT` as environment variables in GitHub Actions. Supply paths and project name, not credentials.
4. Set repository variable `NINE_DRIVE_DEPLOY_ENABLED=true` for manual releases. Verify CI yourself before approving manual runs. `NINE_DRIVE_AUTO_DEPLOY=true` also allows successful Deployment CI pushes to `main`. Both paths reject a stale SHA.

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
for a confirmed legacy backend); restore `media-worker`, `compression-worker`,
`processing-worker`, `rendition-image-worker` and `rendition-video-worker`
when they were present in the baseline (or remove them when they were not), and
repeat for `frontend` if needed and verify its app shell. Confirm the original
MySQL container is still healthy and all restored services use the expected
image IDs. Remove the pending symlink only once the project is back in a known
good state; keep the recorded baseline if investigation is ongoing. If all app images were restored but readiness is failing, investigate
migration compatibility; do not assume rolling back an image reverts a schema.
Old and candidate image tags are retained for recovery. Manage their retention
outside deployment, only after confirming which tags and images remain in use.

## Test without Docker

```sh
bash -n ops/release/deploy.sh
python3 ops/release/test_release.py -v
```
