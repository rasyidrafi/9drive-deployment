# Built-in smart posters: implementation and verification

Application: `6e6a13a49cb8d254ca1b91bcf4e032fb641ba975`. Comparison image: the previously running media worker (`9cadc61`, deployment `c3fc437`), tagged locally before building. [Plan and acceptance criteria](smart-thumbnail-generation.md) · [operations](../ops/media/README.md) · [unchanged external contract](media-worker-protocol.md).

## Architecture and scope

- `backend/src/modules/media-frames/sample.ts` accepts a buffer or a cancellable inclusive-range reader. `sampleAnimation` and `sampleVideo` return chronological RGBA canvases, dimensions and normalized presentation positions. Positions are not seconds; zero is also used when duration is unknown. Samples are at most 384 pixels per edge, suitable for low-resolution analysis, not detailed OCR. No account, model, queue, credential or thumbnail encoding dependency. `rankFrames` returns viable frames with scores and similarity groups. A future consumer can use several groups, or take the unranked timeline. No AI task is connected to it yet.
- `media-renderer/renderer.ts` applies the one-poster policy. It encodes the highest-ranked sample once as a profile-1 static WebP. No model or cloud calls. Still images retain the normal single-image path. Only the import location changed for the two AI consumers of still-image utilities.
- GIF and animated WebP use bounded sequential composition including alpha, delta rectangles and disposal. APNG (`image/png`) and timed AVIF use restricted FFmpeg/ffprobe pipes with bounded metadata. Targeting is by display duration, not frame number. The first frame is a candidate, not an unconditional result. The image decoder serializes composition across slots. Image inputs are read once (16 MiB ceiling). The maximum sampled animation prefix is 240 frames and 160 million decoded pixels; large canvases reduce reachable duration. Sharp operations have local deadlines; cancellation is checked between operations, not instantly inside native calls.
- `backend/native/video.c` uses seekable libav callbacks. It receives a length, not a file path, URL or token. The parent supplies lease-scoped bytes. The demuxer resolves sync points and container metadata; the old MOV relocation parser and 24-frame CLI selector were removed. With no duration, decode short forward batches. If a later seek fails, keep complete candidates. Never turn an authorization failure or failed read into a published result. No valid frame means rendering fails. The native process limits reads to ten aligned 512 KiB windows and has independent allocation, packet and decode limits. The outer reader enforces 12 requests and 8 MiB total. Provider-side SDK retries outside the reader are not included.
- Frame scoring considers visibility, sharpness, detail, exposure, repeated content and proximity to the middle. It operates on reduced samples, not full-size originals. It does not understand the semantic importance of a scene. PQ and HLG receive a simple SDR preview transform, not mastering-grade tone mapping.
- No worker protocol, job shape, cache identity, volume, database, model or consent changes. No regeneration of healthy existing outputs. Approved external results receive only normal security, format and integrity checks, without a second visual assessment or another original fetch.

## Indexed video: actual decoder and final WebP

Four generated 64-second videos, 320×180, 15 fps, two-second GOPs. Each starts with 8 seconds of near-black content occupying more than the old 512 KiB prefix. All four yielded six distinct samples spanning the three thirds. The check matched decoded WebP pixels to the actual source scene and sample, not just an intended seek time. Both direct sampling and complete rendering were exercised separately; counts below are for a single render.

| Fixture | Source bytes | Reads | Requested bytes | Selected time |
| --- | ---: | ---: | ---: | ---: |
| Faststart MP4 / H.264 | 11,953,042 | 9 | 4,718,592 | 57.267 s |
| Tail metadata MOV / H.264 | 11,952,954 | 10 | 5,137,210 | 57.267 s |
| WebM / VP8 | 11,952,922 | 8 | 4,088,602 | 32 s |
| WebM / VP9 | 12,168,598 | 8 | 3,779,990 | 57.267 s |

The new worker may fetch **more** bytes than the old prefix-only worker. The benefit is a usable poster when the opening does not represent the content, not a reduction in cold provider traffic.

## Mixed synthetic load

Three independent runs per worker version, 100 rounds per run. Each round schedules a still JPEG, animated GIF, animated WebP and a non-seekable-duration WebM fixture together. Simulated input delay 25 ms, one read per fixture. Same CPU-only Docker caps (2 CPUs, 2 GiB RAM, 128 PIDs), no network, unprivileged, read-only. Values are medians of the three run percentiles, milliseconds from render invocation to encoded output. This measures cold processing only; not API latency or server cache hits.

| Input | Previous p50 / p95 | Smart p50 / p95 | Near-black outputs, previous → smart |
| --- | ---: | ---: | ---: |
| JPEG | 40.58 / 47.13 | 37.15 / 40.08 | 0 → 0 |
| GIF | 39.08 / 44.71 | 89.05 / 113.49 | 300 → 0 |
| Animated WebP | 42.35 / 49.73 | 179.79 / 202.48 | 300 → 0 |
| WebM | 118.01 / 122.20 | 123.59 / 137.95 | 300 → 0 |

No render failures in 1,200 attempts per version. Maximum sampled cgroup peak was 67.6 MiB previously and 137.7 MiB with smart selection. These are **repeated examples**, not 900 distinct animations or a population estimate. Animated-image generation now costs more CPU and time. Unchanged JPEG timing differences should not be treated as a guaranteed improvement.

## Reproduction

From `9drive/backend`, with dependencies installed, host FFmpeg/ffprobe and Docker. Use an empty scratch directory; the fixture generator writes a manifest with hashes and encoder details. Do not publish any credentials or mount a live library.

```sh
scratch=$(mktemp -d)
node benchmarks/smart-video.mjs --generate "$scratch/video"
docker build -t poster-worker .
cp -r benchmarks tests "$scratch/"
printf '%s\n' 'FROM poster-worker' 'COPY benchmarks benchmarks' 'COPY tests tests' 'COPY video video' 'ENTRYPOINT ["node"]' > "$scratch/Dockerfile"
docker build -t poster-check "$scratch"
check() {
  docker run --rm --network none --memory 2g --cpus 2 --pids-limit 128 --cap-drop ALL \
    --read-only --tmpfs /tmp:size=256m,exec --user 10001:10001 poster-check "$@"
}
check benchmarks/smart-video.mjs --check video
check --import tsx --test tests/media-renderer.test.ts tests/media-animation.test.ts tests/media-frame-score.test.ts tests/media-sequence.test.ts tests/media-video-reader.test.ts tests/media-budget.test.ts tests/media-timeline.test.ts
for run in 1 2 3; do check benchmarks/smart-load.mjs 100; done
# Longer soak: check benchmarks/smart-load.mjs 100 1800
```

For baseline load, substitute the previous worker image in the scratch Dockerfile and run only `smart-load.mjs`. For local backend tests build `9drive-video` as documented in the application README. Use only migrated disposable MySQL schemas for integration tests. Full backend core and AI builds/tests, frontend core and AI builds/tests, isolated Docker E2E and deployment checks are separate from the fixture runner.

## Coverage boundaries

The Docker image passed the focused suite including composited GIF/WebP, APNG, timed and alpha AVIF, video rotation, PQ/HLG, malformed inputs, budget exhaustion, cancellation and IPC framing. End-to-end Chromium verified an actual black-to-red GIF through upload, emulated S3, worker, private delivery and Gallery. MySQL integration tests verified intentionally plain external posters are served byte-identically without extra provider reads or built-in work; malformed and stale submissions remain rejected.

Not complete: blind two-person review of 60 distinct held-out files, a continuous 30-minute soak, the entire adversarial/real-provider matrix and a live rollback rehearsal. The documented acceptance checklist remains open for those items. External codec internal hidden-frame work is estimated from packets, not independently measured. Unsupported AVIF color profiles, complex auxiliary tracks and non-square timed AVIF may fail rather than be silently misinterpreted. Sparse indices, long GOPs and high-resolution inputs may yield only the opening or an incomplete timeline. No universal quality claim or AI classification change follows from these measurements.
