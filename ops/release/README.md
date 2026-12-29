# Production releases

The release script upgrades an existing Linux Compose deployment with the direct-storage architecture. Native hosts follow the [native release guide](../../9drive/docs/native-release.md). Build and deploy trusted workers separately on the worker host.

## First cutover

The move to external workers requires a coordinated upgrade. Drain uploads and leases. Stop all old writers and local executors, preserve originals and back up MySQL and protected configuration. Keep obsolete media caches out of the new receipts directory. The database migrations replace local media blobs with metadata, requeue saved manual selections and invalidate obsolete derived records. A pre-cutover binary cannot consume the new schema. Use matching control images and worker clients throughout the cutover.

## Subsequent releases

The script requires running backend, frontend, image and video coordinators, and a recovery coordinator with the `io.9drive.control-plane=direct-s3-v1` image label. It rejects obsolete local executor containers, including stopped orphans. Maintain the existing MySQL volume and container. Check the schema for image rollback compatibility before using automation.

- Use a dedicated, clean Linux checkout with `git submodule update --init 9drive`. Even ignored files inside the submodule block deployment. Install Python 3, Bash, Git, GNU coreutils, flock, curl and Docker Engine 25+ and Compose 2.20.2+ with BuildKit. The script uses `/var/run/docker.sock` and an isolated client config; base images must be publicly accessible.
- Use the existing project name (`docker compose ls`) and a fixed local state directory outside all checkouts. The invoking user must own the directory (0700) and env file (0600 or 0400). Do not change files, run Compose manually or prune images during release.
- Back up MySQL first. Image rollback **does not restore configuration, data or migrations**. Check that previous images support the new schema and environment. Never publish environment, inspection or rendered Compose output.

Invoke the release from the repository root.

```sh
ops/release/deploy.sh --project 9drive-deployment \
  --state-dir /srv/9drive/release-state \
  --env-file /srv/9drive/config/production.env
```

Optionally use `--expected-sha` to pin the deployment commit. The script records the previous images, builds the frontend and control services, checks backend readiness, replaces the coordinators and refreshes frontend nginx when needed. It verifies HTML, proxied readiness, image identities and the original MySQL container. It cannot undo database migrations, configuration changes or provider writes.

## Optional GitHub Actions deployment

1. Protect `main` and review changes to workflows, Compose and the app pin. Create a `production` environment restricted to `main` with trusted reviewers and no self-approval or bypass.
2. Restrict the dedicated Linux runner group `9drive-production` to this repo and `OWNER/REPO/.github/workflows/deploy.yml@refs/heads/main`. Apply the same runner label. Labels alone do not isolate jobs. Never share the host, daemon or workspace with PRs or untrusted code. Leave deployment off if these protections are unavailable.
3. Provision the private files outside the runner workspace. Set `NINE_DRIVE_ENV_FILE`, `NINE_DRIVE_STATE_DIR` and `NINE_DRIVE_COMPOSE_PROJECT` as environment variables in GitHub Actions. Supply paths and project name, not credentials.
4. Set repository variable `NINE_DRIVE_DEPLOY_ENABLED=true` for manual releases. Verify CI yourself before approving manual runs. `NINE_DRIVE_AUTO_DEPLOY=true` also allows successful Deployment CI pushes to `main`. Both paths reject a stale SHA.

## Interrupted release

A surviving `<project>.pending` symlink points to a private baseline and rollback override and blocks the next release. Disable automated deployment before investigating. Confirm there is no active release and take the same host lock. Check image IDs and schema compatibility before any operator recovery. Keep the baseline, configuration and original checkout available.

Restore only compatible control services, starting with the backend. Check `/ready`, image IDs, coordinator status, proxied readiness, frontend shell and the MySQL identity before clearing a pending marker. Reconcile external workers independently. Leave the marker and investigate if any checks fail.

## Offline tests

The scripted tests use simulated commands and synthetic configuration. See [host check rules](../../AGENTS.md).

```sh
bash -n ops/release/deploy.sh
python3 ops/release/test_release.py -v
```
