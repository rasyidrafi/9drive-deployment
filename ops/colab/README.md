# 9Drive interactive Colab workers

`Worker-Flagship.ipynb` is a clean backup template, not a hosted service. Reuse the existing private Drive notebook rather than uploading a fresh copy for every session. The original includes a separate GPU check. The T4 runs SmolVLM-500M-Instruct with OPUS-MT English → Indonesian (GPU FP16, ~1.31 GB of weights combined), SigLIP 2 Giant-opt 384 (classification + 1536-dimensional embeddings), YOLO11x, PP-OCRv5 Server and AntelopeV2 (SCRFD + 512-dimensional ArcFace). Review model terms before use, especially restrictions on pretrained face weights. Only use for media with appropriate consent. The initial weight download exceeds 24 GB. This notebook does not change automatic routing or merge vector spaces. The external face profile does not enable People grouping. Budget for the original model download on every fresh runtime.

## Setup on the trusted owner machine

1. Ensure the `9drive` submodule is present. Use a private directory: `install -d -m 700 ~/.config/9drive/colab`. Only on a **new** machine, copy `worker.env.example` to `~/.config/9drive/colab/worker.env` with mode 0600. Set the actual HTTPS AI worker URL and private notebook URL there. Do not commit local files.
2. The notebook `API` must be that same endpoint without the final `/ai`. Use a network the runtime is permitted to reach. `GET /api/worker/v2` must advertise AI schema 4. The SDK needs the `/api/worker/v2/ai/` namespace, not the admin UI. Set `ONOD` to the server tailnet IPv4 and `WORKER_PORT` to the private TCP Serve listener (9445). This listener forwards TLS to a loopback worker-only Nginx listener. The notebook keeps the original SDK URL for certificate validation and credential binding. Do not expose the admin API, disable TLS checks, or give a notebook network admin credentials.
3. In Settings → Workers → AI create a worker with the six exact grants from `grants.manifest`, concurrency 1 and face consent. First append the two descriptors from `profiles.manifest` to the API’s `AI_PROFILES` JSON array and restart the API with that configuration. Preserve existing profiles. Run `python3 -B ops/colab/enroll.py` on the trusted machine and enter its one-time enrollment token at the hidden prompt. The helper validates and reuses an existing credential without signing in or enrolling again. It never prints the token. Do not use the same worker concurrently on another runtime.
4. Keep a dedicated reusable, ephemeral Tailscale **auth key** (not an API admin token) in `~/.config/9drive/colab/tailscale.key` with mode 0600. Use `NINE_DRIVE_TS_AUTHKEY` in Colab Secrets or select that file at the first prompt. Rotate at expiry. This device inherits tailnet ACLs. Tailscaled uses in-memory state, no inbound connections and a loopback userspace HTTP proxy. Disconnect and delete the runtime after use.
5. In Colab Secrets add the single-line contents of the private `flagship.json` as `NINE_DRIVE_FLAGSHIP`. Allow only your reviewed notebook to access it. After a model change use the current grant-bound file and update this secret before reconnecting. Alternatively, use the notebook file picker for each new runtime. Never paste the credential into notebook code, outputs, chat, or a shared Drive folder. Review all code before granting access or using Run all.

6. Add three distinct registrations in 9Drive Settings → Workers with concurrency one and the exact tasks below. Store the three tokens in `~/.config/9drive/colab/media-workers.json` (mode 0600) as a JSON object with keys `media`, `processing`, and `compression`. Do not reuse the always-on machine’s tokens. Use this file at the prompt or store its contents in `NINE_DRIVE_MEDIA_WORKERS` in Colab Secrets. The private listener needs these three API namespaces too; `nginx-worker.conf.example` is the loopback TLS target for private Tailscale Serve TCP forwarding only.

| Key | Tasks |
| --- | --- |
| media | image.thumbnail, video.thumbnail |
| processing | image.rendition, video.rendition, video.frame, ai.preview, people.thumbnail, people.grouping |
| compression | image.compress, video.compress |

## Subsequent sessions

Explicitly authorize the dedicated compression registration ID in `TRUSTED_COMPRESSION_WORKER_ID` before starting the notebook. Keep soy-wb as the pinned recovery and verification worker. Do not share the private recovery credential or attach the recovery coordinator to the notebook.

Open the existing private notebook from `worker.env` with the version pinned by this deployment. Run the connection check first. Cells 2–5 download and test the models. Cell 6 authenticates. Cell 7 sets up Bun, FFmpeg, the native frame helper and the isolated decoder. A runtime without the required sandbox cannot run these media workers. Cell 8 checks the GPU and starts the three media workers and AI runner. Stop the cell to stop all four workers. Delete the runtime to disconnect Tailscale and discard temporary files.

Only enable the notebook for media you consent to process on Google infrastructure. Media workers can receive original files. The AI runner receives bounded previews only. The operator controls task grants, owner routing and which compression workers can publish. No bucket credentials are required.

### Direct transfers

Every file transfer uses a short-lived signed HTTPS request to S3. Thumbnails, renditions, review clips, HLS, People images and compressed outputs stay on the source account. The API issues tickets, verifies leases and checks provider metadata. When S3 omits a checksum, the trusted worker reads the pinned generation back from S3 and verifies its SHA-256. A rejected capability fails explicitly. Rerun the installation cell after upgrading the API.

Compression attempts automatic recovery on the worker. Repaired and partial results are separate verified derivatives and preserve the original. Healthy jobs follow the configured review policy. See the [compression guide](../../docs/workers/compression.md).
