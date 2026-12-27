# 9Drive deployment

This repository pins the [9Drive application](9drive/README.md) as a Git submodule. Run Compose from **this root**, not both checkouts. Edit shared services in `9drive/docker-compose.yml`; the root Compose files inherit them and override deployment policy.

## First install

```sh
git submodule update --init 9drive
cp .env.example .env
chmod 600 .env
# Fill in the four required secrets with separate random hex values.
docker compose config -q
docker compose up -d --build
docker compose ps
```

Register the first admin at <http://localhost:5173> before exposing the site. Keep ports on loopback behind [HTTPS](nginx/9drive.conf.example). Back up MySQL, secrets and provider data. Never remove volumes during upgrades.

## Operator guides

| Task | Guide |
| --- | --- |
| Upgrade an existing stack | [Release, GitHub Actions and rollback](ops/release/README.md) |
| Configure storage | [Upload limits and cleanup](docs/storage/uploads.md) · [Direct S3 playback](docs/storage/direct-playback.md) |
| Serve previews | [Playback and verification](docs/media/playback.md) · [Rendition workers and queue](docs/media/renditions.md) |
| Manage workers | [Thumbnail operations](ops/media/README.md) · [Thumbnail protocol](docs/workers/thumbnail-protocol.md) · [Compression](docs/workers/compression.md) |
| Enable optional AI | [Build and consent](9drive/docs/core-and-ai.md) · [Local workers](ops/builtins/README.md) · [Profiles and indexing](9drive/docs/vector-index.md) |
| Set up private People groups | [Fresh installation and deletion scope](9drive/docs/people.md) · [Private Qdrant overlay](9drive/docs/vector-index.md) · [Required offline model release](9drive/worker/examples/real_models/FACE_MODELS.md) |

For a manual inference-worker image build, use `9drive/` as the build context: from this checkout, run `(cd 9drive && docker build -f worker/Dockerfile .)`. Use `worker/Dockerfile.real` for the real-model image after preparing the required artifacts. The AI worker uses [schema 3 on transport v2](9drive/contracts/worker/v2/AI.md).

## Verify changes

```sh
bash ops/media/check.sh
node --test ops/media/edge.test.mjs
bash -n ops/release/deploy.sh
python3 ops/release/test_release.py
```

Push application commits before updating the `9drive` pin. Deployment CI builds that exact revision and runs the isolated browser suite.
