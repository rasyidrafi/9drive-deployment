# Media preview end-to-end tests

Run from the deployment repository root:

```bash
./9drive/e2e/media-run.sh
```

Prerequisites: a working Docker Engine and Docker Compose with permission to build and run containers, enough disk/CPU for the backend and frontend images, and network access during image builds. The script gives each run a unique Compose project, builds the **current local** app source and runs Node's test runner in a Chromium container. It exits nonzero on a failed test or setup, and removes that project's containers, volumes, network and local images on exit. An uncatchable termination may require manually removing the exact `nine-media-e2e-*` project printed by Compose.

The suite extends `9drive/e2e/compose.yaml` with `compose.media.yaml`. MySQL, the Moto S3 service, backend, Nginx frontend, thumbnail and compression workers are real disposable test services on an internal network. Separate image and video processes run `node dist/modules/renditions/worker.js image|video` with the backend and both workers sharing `RENDITION_ROOT`. The rendition workers have read-only root filesystems, separate temporary filesystems and CPU/memory/PID limits. No host ports, host data mounts, inherited deployment `.env`, or external storage credentials are used; the runner has hard-coded test-service addresses and refuses off-origin fixture requests.

## Coverage

- Uploads three generated fixtures through the real logged-in UI: a 2000 × 1200 PNG with known colored regions; a short, fast-start H.264 MP4 for direct playback; and a silent 720p MPEG-4 Part 2 MP4 that requires conversion to H.264 HLS. FFmpeg generates the videos inside the isolated browser container; there are no external media downloads. A separate browser context opens shares without login.
- Requests a private preview capability and public share; checks the manifest state and relative, same-scope paths. Verifies anonymous/cross-account denial of `GET /files/:id/medium` and cross-account denial of `POST /files/:id/preview-token`. Checks the authenticated medium and private/public image artifacts are identical where applicable, WebP-decodable at 1600 × 960 with the expected pixels, and smaller than the original fixture. It opens Gallery and public viewers with ready renditions and verifies neither requests the original.
- Checks both private and public original-video proxies and HLS segments for byte-identical bounded, open-ended and suffix `206` ranges, accurate `Content-Range`/length, and `416` for an unsatisfiable range. `Content-Range` is checked on `416` if present. Derivative responses must not be shared-cacheable.
- Parses master and variant VOD playlists, follows every playlist, fMP4 init and segment under each private/public capability, checks MIME types and availability, and tests segment ranges. Where present, the poster must be WebP. In both private and public Chromium viewers it starts direct and warm HLS video, checks a frame was actually presented with `requestVideoFrameCallback`, seeks to six seconds, confirms playback continues and presents another frame, and verifies warm HLS requested a playlist.
- Revokes an image share and verifies its discovered resources are denied. Expires a video share in the disposable MySQL fixture, then separately revokes a replacement share; both must deny the original, manifest, master, all discovered variants, init files, segments and poster. Finally it verifies a correctly signed expired private capability is denied, a valid owner can obtain another, and trashing the file revokes its already-discovered children and prevents renewal. No capability URLs are intentionally logged.

Expiry is deterministic: the test updates only the fixture share's row in isolated MySQL. The current private capability is an HS256 JWT, so the test re-signs its claims with the known **test-only** secret, first proving a future-dated control works and then testing an expired signature. If the session format/signing domain changes, update that fixture rather than using a real secret or altering the host clock.

## Observed run and limits

`./9drive/e2e/media-run.sh` passed **12/12** tests using Docker, Moto S3 and containerized Chromium. The renewal test triggers the nine-minute timer early, obtains a new capability from the actual API and checks that a replacement HLS player restores the paused position within half a second. A separate test exercises an expired signed capability. Earlier development builds saw a direct-video startup timeout; subsequent runs passed.

This suite does **not** test Google Drive or a deployed reverse proxy, native Safari/iOS or Android HLS, real provider disconnect/backpressure or ignored-Range behavior, network throttling/adaptive switching, audio sync, orientation/HEIC/animation, concurrent-encode deduplication or source replacement during an encode. The timer test is not a real-time ten-minute soak. It does not measure the plan's p50/p95 or transfer-cost targets. Those remain separate validation tasks under [the media preview plan](media-preview-and-streaming.md).
