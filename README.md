# 9Drive deployment

The [application](9drive/README.md) is a pinned submodule. This repository owns deployment policy, nginx and systemd units. The application host runs authentication, metadata, scheduling and signing. Browsers and trusted external workers transfer originals and general file contents directly over signed S3 HTTPS requests. The API can also serve [verified WebP thumbnail replicas](9drive/docs/storage/thumbnail-replicas.md) from private storage when enabled. Heavy processing and media scratch belong on a separate worker machine.

## First installation

1. Initialize the submodule with `git submodule update --init 9drive`. Use this repository root for Compose. Use Linux with host networking support for the loopback recovery coordinator.
2. Copy `.env.example` to a private `.env` with mode 0600. Set unique secrets and the public HTTPS origin. On a fresh database use the deliberately unregistered ID `pending-enrollment` for each required worker ID until registration. Keep the site on loopback during setup.
3. Start only the registration services with `docker compose up -d --build mysql backend frontend`. Register the owner at <http://localhost:5173>. Enroll trusted owner-scoped thumbnail, processing and compression workers. Keep the one-time tokens on the worker host.
4. Set `TRUSTED_COMPRESSION_WORKER_ID` to the authorized compression IDs separated by commas. Set `MEDIA_RECOVERY_REMOTE_WORKER_ID` to a processing registration granted both rendition tasks. Provision the [private TLS coordinator](9drive/docs/storage/media-recovery.md). Mount a directory containing `server.crt` and `server.key` via `MEDIA_RECOVERY_TLS_DIRECTORY`. Only the certificate goes to the worker.
5. Validate the configuration with `docker compose config -q`. Start the complete control stack with `docker compose up -d --build`. Start [external workers](9drive/workers/README.md) from the same revision on their separate machine. Check readiness, registered grants, heartbeats and owner routes before opening [HTTPS ingress](nginx/9drive.conf.example).
6. Connect an [HTTPS S3 account](docs/storage/uploads.md). Protect MySQL, provider data and encryption keys with independent backups.

## Operator guides

| Task | Guide |
| --- | --- |
| Upgrade | [Compose releases](ops/release/README.md) · [Native release](9drive/docs/native-release.md) |
| Configure storage | [Direct upload and cleanup](docs/storage/uploads.md) · [Direct playback](docs/storage/direct-playback.md) |
| Serve previews | [Playback](docs/media/playback.md) · [Rendition scheduling](docs/media/renditions.md) · [Thumbnail replicas](9drive/docs/storage/thumbnail-replicas.md) |
| Manage workers | [Thumbnail operations](ops/media/README.md) · [Thumbnail protocol](docs/workers/thumbnail-protocol.md) · [Compression](docs/workers/compression.md) · [Recovery](9drive/docs/storage/media-recovery.md) |
| Enable optional AI | [Build and consent](9drive/docs/core-and-ai.md) · [Profiles and indexing](9drive/docs/vector-index.md) · [Worker contract](9drive/contracts/worker/v2/AI.md) |
| Manage People | [Scope and deletion](9drive/docs/people.md) · [Offline model release](9drive/worker/examples/real_models/FACE_MODELS.md) |

## Validation

Use the guarded checks in [AGENTS.md](AGENTS.md). Deployment CI checks Compose with synthetic configuration, tests nginx on loopback, simulates release failures with fake commands and exercises isolated S3, MySQL and Chromium. Keep live services and real credentials out of validation. Publish the application commit before advancing this repository's pin.
