# Production releases

The release script upgrades an existing Linux Compose deployment with the direct-storage architecture. Native hosts follow the [native release guide](../../9drive/docs/native-release.md). Build and deploy trusted workers separately on the worker host.

## First cutover

The move to external workers requires a coordinated upgrade. Drain uploads and leases. Stop all old writers and local executors, preserve originals and back up MySQL and protected configuration. Keep obsolete media caches out of the new receipts directory. The database migrations replace local media blobs with metadata, requeue saved manual selections and invalidate obsolete derived records. A pre-cutover binary cannot consume the new schema. Use matching control images and worker clients throughout the cutover.

## Native Bull deployment

The native 9Drive control plane runs on Bull. The external workers remain on soy-wb: compression, processing, thumbnail and transfer use Bun directly on the host; AI and face use their existing host Python environment. The `9drive-ono-*` worker unit names are historical. The committed thumbnail and transfer SSH tunnel units connect to Bull.

`check-drain.sh` targets Bull by default and reads MySQL in its existing loopback-only container. Only use `check-drain.sh ono` when explicitly inspecting the retired host. Hold the deploy lock, quiesce new admissions and claims, and require a complete, zero-lease result before stopping workers or the API. The check is a snapshot, not a barrier to new leases. It counts fresh `upload_sessions.s3_busy` rows within the 15-minute upload lease, not idle `s3_multipart` sessions. For active S3 files and artifacts, it also conservatively counts future timestamps in `files.verify_after`, `compression_jobs.outputVerifyAfter` and `private_artifacts.verify_after`: these fields store both leases and retry delays, so a deferred retry may temporarily block the check. Schema checks guard optional tables and columns, so a previous release's schema or an empty install reports zero for absent work instead of failing. Verify process working directories for all four control services and all six workers against the exact published app revision after switching. Keep the previous release and protected metadata backups; do not resurrect the old host against stale state.

For a control-host migration or database restore, follow the [rendition backup and restore checklist](../../docs/media/renditions.md#backup-and-host-moves). A MySQL snapshot alone cannot restore Preview readiness. Do not enable traffic or processing claims on a destination with a blank rendition publication directory when the source had existing publications.

On Bull, scope the Filen DNS override to the 9Drive service namespaces. Keep the original public HTTPS endpoint and signed URLs unchanged. Render the [loopback nginx vhost template](../native/9drive-filen-loopback.conf.example) with the existing Filen S3 hostname, issue its certificate with Tailscale, and set `FILEN_S3_HOST` in the private `/etc/9drive/filen-loopback.env` used by `9drive-filen-cert.timer`. The vhost is loopback-only and forwards to the existing local Filen gateway. Browsers and external workers never receive localhost URLs. DuckDNS remains the application hostname; the specific network and release details live in the operator's local deployment runbook.

## Subsequent releases

The script requires running backend, frontend, image and video coordinators, and a transfer coordinator with the `io.9drive.control-plane=direct-s3-v1` image label. It rejects obsolete local executor containers, including stopped orphans. Maintain the existing MySQL volume and container. Check the schema for image rollback compatibility before using automation.

- Use a dedicated, clean Linux checkout with `git submodule update --init 9drive`. Even ignored files inside the submodule block deployment. Install Python 3, Bash, Git, GNU coreutils, flock, curl and Docker Engine 25+ and Compose 2.20.2+ with BuildKit. The script uses `/var/run/docker.sock` and an isolated client config; base images must be publicly accessible.
- Use the existing project name (`docker compose ls`) and a fixed local state directory outside all checkouts. The invoking user must own the directory (0700) and env file (0600 or 0400). Do not change files, run Compose manually or prune images during release.
- Back up MySQL first. Image rollback **does not restore configuration, data or migrations**. Check that previous images support the new schema and environment. Never publish environment, inspection or rendered Compose output.

Invoke the release from the repository root.

```sh
ops/release/deploy.sh --project 9drive-deployment \
  --state-dir /srv/9drive/release-state \
  --env-file /srv/9drive/config/production.env
```

Optionally use `--expected-sha` to pin the deployment commit. The script records the previous images, builds the frontend and control services, checks backend readiness, replaces the coordinators and refreshes frontend nginx when needed. It verifies HTML, proxied readiness, image identities and the original MySQL container. It also checks each coordinator's expected image and running process (and configured health status when present). The transfer coordinator exposes no non-mutating health endpoint; its functional routes either require worker credentials or mutate leases, so the gate copies its mounted `/coordinator/server.crt` into the private work directory and makes a bounded TLS request to `GET /verification/renew` without credentials. A `401` with `PROCESSING_AUTH` proves the pinned certificate listener and auth boundary are alive without mutating state; it does not replace worker heartbeat/claim authorization checks. The same process and socket/auth contract is required for preflight and rollback. It cannot undo database migrations, configuration changes or provider writes.

## Optional GitHub Actions deployment

1. Protect `main` and review changes to workflows, Compose and the app pin. Create a `production` environment restricted to `main` with trusted reviewers and no self-approval or bypass.
2. Restrict the dedicated Linux runner group `9drive-production` to this repo and `OWNER/REPO/.github/workflows/deploy.yml@refs/heads/main`. Apply the same runner label. Labels alone do not isolate jobs. Never share the host, daemon or workspace with PRs or untrusted code. Leave deployment off if these protections are unavailable.
3. Provision the private files outside the runner workspace. Set `NINE_DRIVE_ENV_FILE`, `NINE_DRIVE_STATE_DIR` and `NINE_DRIVE_COMPOSE_PROJECT` as environment variables in GitHub Actions. Supply paths and project name, not credentials.
4. Set repository variable `NINE_DRIVE_DEPLOY_ENABLED=true` for manual releases. Verify CI yourself before approving manual runs. `NINE_DRIVE_AUTO_DEPLOY=true` also allows successful Deployment CI pushes to `main`. Both paths reject a stale SHA.

## Interrupted release

A surviving `<project>.pending` symlink points to a private baseline and rollback override and blocks the next release. Disable automated deployment before investigating. Confirm there is no active release and take the same host lock. Check image IDs and schema compatibility before any operator recovery. Keep the baseline, configuration and original checkout available.

Restore only compatible control services, starting with the backend. Check `/ready`, image IDs, coordinator process/health and transfer TLS auth readiness, proxied readiness, frontend shell and the MySQL identity before clearing a pending marker. Reconcile external workers independently. Leave the marker and investigate if any checks fail.

## Offline tests

The scripted tests use simulated commands and synthetic configuration. See [host check rules](../../AGENTS.md).

```sh
bash -n ops/release/deploy.sh
bash -n ops/release/check-drain.sh
python3 ops/release/test_release.py -v
```
