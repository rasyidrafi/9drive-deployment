# Smart thumbnail generation for animated images and videos

Status: implementation plan, not shipped. Baseline: application `9cadc61`, deployment `c3fc437`. All new limits and targets below are proposed acceptance criteria, not measured results. A failing gate requires tuning and a rerun or an explicit scope decision, not a silent relaxation.

## Definition of done

**An eligible animated image or video gets one useful static thumbnail selected from multiple points in its timeline whenever the source can be sampled safely.** A black intro, transparent opening, brief transition or repeated title card must not win over accessible, representative, clear content. For genuinely uniform, short or partially accessible sources, publish the best valid frame within budget rather than failing just because smart selection could not finish. Never fabricate a frame or fetch an unbounded original.

Completion requires all of the following, not just a working scoring function:

- [ ] Built-in worker, with AI disabled and no external worker, passes the mandatory format and quality matrices below on production-equivalent CPU-only limits. No upload action or settings change needed.
- [ ] Tests prove actual timestamps span early, middle and late content, including a long video with a black opening longer than the old decode window. A later keyframe, not an arbitrary byte offset, supplies the winning image.
- [ ] GIF and animated WebP output matches a fully composited reference at the selected time. Static variants and existing still formats retain orientation, color, transparency and dimensions.
- [ ] Bounded fallback, cancellation, malformed input, concurrency, lease fencing, authentication and external worker eligibility pass the release gates. No unlimited downloads, resource escapes, or stale results.
- [ ] Existing eligible media is upgraded automatically. New grid, list, gallery, album and preview reads converge on the new output; no stale profile served, repeated provider reads on hits, or unnecessary jobs on metadata edits.
- [ ] Reproducible comparative report, fixtures, protocol changes, operator runbook, rollback rehearsal and production smoke evidence are recorded. A benchmark-only prototype or a first-frame-only implementation is not done.

Non-goals: animated thumbnails, hover playback, video transcoding, poster editing, new AI jobs or model dependencies, face recognition, text understanding, changing the six AI inputs, public URLs and frontend decoding of originals. The thumbnail remains a poster, not a summary of every scene. A visually representative frame need not be a semantically important one.

## 1. Current path and constraints

| Area | Baseline | Consequence |
| --- | --- | --- |
| `9drive/backend/src/modules/media-renderer/renderer.ts` | Images up to 16 MiB fetched once, Sharp `pages: 1`; HEIC/HEIF via FFmpeg | GIF/WebP animation is discarded. MIME alone cannot distinguish static and animated. |
| `backend/src/modules/files/thumbnail-media.ts` | FFmpeg `thumbnail=n=24` over the available video prefix, then first frame on failure | Local histogram choice, not temporal sampling. The first 512 KiB and optional 512 KiB MP4/MOV tail do not represent the full timeline. |
| `backend/src/modules/media/{profile,input,scheduler,queue,storage,delivery,version}.ts` | Profile 1, owner-scoped source identity, single-range leased reads, durable derivatives, authenticated revalidation | A renderer-only change would leave old posters indefinitely and allow incapable workers to claim work. |
| `backend/src/scripts/media-worker.ts` and deployment Compose | Three image slots plus one video, 2 vCPU, 2 GiB, unprivileged process, 45 s renderer deadline | Decode work and intermediate memory, not just source bytes, must be bounded. No one-process-per-frame fan-out. |

Paths below are relative to `9drive/` unless noted. Preserve task names `image.thumbnail` and `video.thumbnail`, routing and grants, consent boundaries, automatic enqueue/backfill/repair, priority and lease renewal. Output: exactly one still WebP, longest side ≤384 px, aspect preserved, no enlargement, quality 75, ≤2 MiB, no metadata, animation or hidden original frames. Validate by full decode on publication as today.

## 2. Format contract and detection

| Input | Required behavior |
| --- | --- |
| Single-frame JPEG, PNG, WebP, GIF, AVIF, HEIC/HEIF | Existing fast path. Never interpret a multipage photo collection, embedded preview or auxiliary depth plane as a timed animation. |
| GIF and animated WebP | Mandatory smart path, including variable delays, partial rectangles, alpha, blend, disposal and finite/infinite loops. Read one logical cycle only. |
| APNG (`image/png`) and animated AVIF (`image/avif`) | Require timed-sequence detection and smart selection for valid supported sequences. Verify with real fixtures inside the shipped image, not just format names. If unavailable, resolve decoder support before sign-off or obtain explicit scope change. |
| MP4, QuickTime MOV and WebM | Mandatory smart path for supported video codecs, including late MP4 metadata, variable frame rate and rotation. Test H.264 MP4/MOV and VP8/VP9 WebM at minimum. Ignore cover artwork, audio and subtitle streams. |
| Other MIME types, including separate `image/apng` | No automatic broadening of the current allowlist. If native `image/apng` is needed, explicitly update enrollment, MIME grants, worker capabilities, protocol and tests together. |

Inspect authenticated bytes with bounded container/decoder metadata, not filename or MIME alone. Validate dimensions, lengths, counts, timestamps, offsets and arithmetic before allocating or seeking. Treat missing animation metadata as unknown, not proof of a still when a sequence marker exists. Validate MIME/container consistency. Preserve existing pixel and codec restrictions. Never follow embedded paths, external references or playlists.

## 3. Selection pipeline

Keep I/O and decoding inside the media renderer; the API schedules, authorizes and validates output. Suggested new modules under `backend/src/modules/media-renderer/`: `timeline.ts` (pure planning), `animation.ts`, `video-reader.ts`, `frame-score.ts` (pure scoring), `budget.ts` (shared request/decode limits). Keep the output encoder single and reuse safe helpers from `files/thumbnail-media.ts`. No second registry or parallel thumbnail cache. Do not alter `modules/ai/still-preview.ts`.

1. Establish one monotonic deadline and budget object for the entire attempt. Probe once, reserve fallback resources, and retain any valid opening frame. Do not reset counters on seek, decoder restart, or fallback.
2. Request five targets at 10%, 30%, 50%, 70% and 90% of displayed duration, plus an opening candidate. Short sources use distinct available frames. Collapse duplicate targets and near-identical actual frames, retaining their temporal coverage. If capacity remains, sample a missed interval around a scene change or an unsampled part of the timeline, never more than eight scored candidates.
3. Use actual presentation timestamps and display durations, not frame ordinal divided by nominal FPS. Apply rotation, aspect correction, orientation and consistent color conversion before measuring. Compare low-resolution previews (≤96 px edge); keep only the current best or a bounded set of ≤384 px candidates for final encoding. Never encode a contact sheet.
4. Score, select and encode. Publish only after current source, task, profile, worker and lease are rechecked. No intermediate image leaves the worker except the final result. Do not persist per-file analysis or expose raw diagnostics in Jobs.

### Animated images

Parse delays and canvas bounds without decoding every frame into a tall raster. Build a cumulative display timeline, normalize missing/zero GIF delays to a documented deterministic duration (start with 100 ms), respect valid short delays and ignore loop count. For unknown duration with a trustworthy frame count, sample by index and mark reduced confidence. For unknown count and duration use a bounded sequential sample.

Decode forward once, maintaining the logical canvas and only the buffer needed for disposal. Compose subrectangles using the format's blend/source rules, capture the displayed canvas before disposal, then apply background or restore-previous semantics. Seeking directly to a delta rectangle is invalid. Prefer a tested compositor provided by the installed decoder. Confirm the deployed Sharp/libvips and FFmpeg build actually handles animation, especially WebP; do not assume `pages: -1` is safe or that FFmpeg supports every animated container. Reject any path that allocates an unbounded frame stack. If a new library is necessary, document packaging, license, memory behavior and CPU measurements before adoption.

### Video and remote range access

Never estimate seek positions with `fileSize × timeFraction`. Variable bitrate, inter-frame dependencies and interleaved streams make this incorrect. Choose a range-aware demuxer with bounded random-access callbacks. Preferred spike: a sandboxed decoder with a seekable read adapter backed solely by the existing lease-scoped input client. Compare against a restricted container-index reader plus safe in-memory remux if the adapter is unavailable. Decide using real MP4/MOV/WebM fixtures before building the production path. No decoder access to provider URLs, credentials, general network protocols or arbitrary local files. Do not concatenate arbitrary chunks or put tokens in CLI arguments.

- Start with ≤512 KiB at the head. Reuse bytes for source probing and the first candidate. If needed, read ≤512 KiB at the tail for MP4/MOV metadata or WebM cues. Merge overlap and reuse cached intervals. Small sources fitting in the initial window need only one provider read.
- Identify the primary timed video track, track timescale, presentation offset, duration and valid seek points. Account for edit lists, B-frame presentation order, keyframe dependencies and cluster boundaries. Use the demuxer's validated index rather than inventing an index for fragmented MP4, absent WebM cues or damaged metadata.
- Prioritize middle, then early and late points before refinement. Seek to the preceding sync sample; decode forward only within budget, using the closest valid displayed frame if the exact target is unreachable. Record actual timestamps in test traces. Adjacent targets sharing a GOP reuse work. A cached span must not trigger another provider request.
- Unknown duration, sparse index, very long GOP, high bitrate or incomplete metadata: use safe reachable sync samples, then representative prefix selection, then first valid frame. Keep existing safe MOV relocation only where it serves bounded prefix decoding. A malformed or unauthorized range is not permission to retry a full download.
- For each read verify exact range, total length, source identity and expected encoding; reject ignored Range (`200` on a partial request), inconsistent totals and truncated reads. Recheck the lease on every request and final publish. Cancel outstanding streams immediately on abort. Do not mix bytes from separate versions; use provider revision/conditional reads where available. Explicitly document residual out-of-band S3 overwrite risk if no immutable provider version is available.

### Deterministic visual scoring

Initial heuristic, subject to calibration on a development set only. Use normalized values in [0,1] with fixed documented bins and rounding. Keep this independent of AI and cross-file content.

- On visible pixels compute alpha coverage, luminance percentiles, clipped black/white share, compact color histogram, spatial contrast, entropy and edge strength after slight denoising. Ignore fully transparent RGB; evaluate transparency against both light and dark backgrounds. Ignore stable letterbox bars for scoring, not for output cropping.
- Flag a near-empty candidate if visible coverage is below 2%, or >98% of visible pixels are near one luminance extreme with a tiny luminance spread and negligible edges. Penalize obvious fades, severe blur and near-uniform frames only relative to available alternatives. Do not reject minimal logos, night scenes, white slides or line art solely for low entropy.
- Group perceptually similar samples using histogram and spatial differences. Retain coverage weight but cap the influence of repeated intros or frozen overlays. Estimate representativeness by similarity to other viable samples across time, not just central position. No bonus for high-frequency noise or text density alone.
- Initial score: `0.35 × representativeness + 0.25 × sharpness + 0.20 × contrast/detail + 0.15 × usable exposure/alpha + 0.05 × temporal centrality`. Rank viable frames before near-empty ones. Break ties by proximity to timeline midpoint, then earlier actual timestamp, then stable decode order. If all candidates are flagged, choose the least degraded valid frame. Uniform content is a valid success, not a retry loop.
- Report selected timestamp and component scores only in isolated test artifacts. Verify that the final WebP corresponds to the scored frame, including alpha, not a second decode at a different seek point.

## 4. Hard limits, errors and privacy

| Resource | Proposed ceiling per attempt, including probing and fallback |
| --- | --- |
| Animated image source | Existing 16 MiB limit; one original read. No extra provider calls for frame sampling. |
| Video provider traffic | ≤8 MiB requested in total, ≤12 input requests, ≤1 MiB per range; never request the full object as fallback. Charge requested spans before dispatch, including failed reads. Do not deliberately fetch a whole large file. |
| Decode | ≤8 scored candidates; ≤240 animation frames or 120 decoded video frames; ≤160 million cumulative decoded pixels; existing per-frame pixel cap still applies. Bound probe packets, canvas bytes, index entries and native allocations independently. |
| Memory and CPU | Keep 2 vCPU / 2 GiB and 3+1 slot upper bounds. Start with one concurrent deep animation decode and one video decode. Bound native threads. Target peak container working set <1.6 GiB during mixed load. Reduce admission before raising deployment limits. |
| Time | Existing 45 s absolute renderer deadline. Reserve last 5 s for fallback encoding and cleanup; maintain heartbeat and lease renewal. No child survives cancellation, lease loss, shutdown or timeout. |

Enforce video request and byte caps for **all** workers, not merely in the built-in client. Design a server-side atomic per-lease reservation before provider access, shared across replicas, keyed by job and lease generation. Reset only on a new lease, never heartbeat. Include concurrent requests, suffix/open-ended ranges, stream failures and provider retries in accounting. Disable hidden SDK retries or charge them. Count any image capture-date enrichment within the same one-read path. Reject oversize/absent ranges on large videos before origin I/O. Bound a misbehaving origin by terminating immediately on unexpected headers or excess body; distinguish requested bytes from unavoidable network buffering in measurements. If persistent counters require a migration, include it in the release and rollback plan; do not assume a code-only rollout.

| Condition | Action |
| --- | --- |
| Good candidate available, further sampling budget exhausted or index unavailable | Encode best valid candidate; count a bounded fallback reason, no job retry. |
| No usable frame, malformed or unsupported source, hard input limit | Existing safe permanent failure classification; no endless repair or blank synthetic poster. |
| Temporary provider error, no candidate | Existing bounded retry/backoff. Respect shared cooldown and storage pressure rules. |
| Lost lease, changed source, revoked worker, access denied or invalid source response | Abort, discard buffers, never publish partial/stale content. No fallback bypass. |
| Low disk, failed publication or corrupted stored output | Preserve Phase 2 postponement, fenced repair and cleanup behavior. No extra original read on healthy delivery. |

Use only aggregate counters by media class, outcome and bounded reason: smart, single-frame, degraded, budget, unsupported and failure. Track candidate count, CPU/wall time, requested/received bytes, reads, peak memory, retries and queue age. No paths, file IDs, account names, hashes, tokens, frames, source URLs or user-provided metadata in metrics/logs. No new external data transfer. Keep worker sandbox, MIME validation, decode limits, private storage and authenticated delivery intact.

## 5. Profile, external workers and existing files

1. Introduce one current rendition profile **2**; keep a single renderer and a single output contract. Bump `profileVersion` in the shared profile module, not scattered constants. Since animated and static files share MIME types and discovery happens after download, explicitly accept a one-time regeneration of still images rather than guess from filenames. Estimate bytes, storage headroom and queue drain time before production approval. Do not mutate source identity or rerun AI jobs.
2. Require a current profile declaration on heartbeat and enforce it at claim, input, renewal and publish. Update built-in and external clients, persisted capabilities as needed, example payloads, admin availability and `docs/media-worker-protocol.md` together. An old external worker must never block a compatible built-in worker under `prefer-external`. Under `external-only`, show unavailable and leave jobs queued, never break the routing policy. No compatibility alias. Ability declarations are not proof of selection quality: provide a conformance fixture suite for external implementations and state the trust boundary.
3. Audit `sourceVersion`, `thumbnailVersion`, ETags, job uniqueness, hints, backfill cursor, retry, obsolete-output cleanup and DTOs for profile fencing. Old jobs must not publish into the current profile. Reset or version the resumable backfill cursor so already-scanned owners are covered. Deduplicate demand and background enqueue; prioritize visible media. Keep trash untouched until restore; verify restored items converge to profile 2.
4. Coordinate worker drain and API upgrade; do not let mixed-profile cleanup delete active outputs. Stop old workers claiming, wait for active leases or expire safely, pause cleanup, take consistent database and media snapshots, then switch API and worker together. Retain rollback material outside the live serving path. Use a small canary batch, then rate-limited backfill under measured provider quotas. Stop backfill on quota exhaustion, disk reserve or excessive foreground latency. Never run a mass reset of all jobs.
5. Confirm old version URLs reject safely, pending returns private `202` with retry guidance, fresh listing versions replace resident URLs, matching authorized reads revalidate with `304`, denied reads are `no-store`, and unchanged source metadata does not regenerate. A tab holding a pre-upgrade listing must refresh its DTO on stale-version failure without a retry loop. Verify this behavior explicitly, implement if missing.

## 6. Delivery sequence and decision gates

| Step | Deliverable | Stop/go check |
| --- | --- | --- |
| A. Freeze baseline | Run current worker against deterministic fixtures and instrument an isolated range origin. Record decoded posters, timestamps, CPU/RSS, provider reads and bytes. | Reproduce old black-intro and transparent-opening failures; no production originals. |
| B. Decoder feasibility | Prototype composited animation and bounded seek adapters in actual Docker image. Test memory and timeout enforcement, image dependencies and codec inventory. | Must reach late meaningful content in MP4/MOV/WebM and render GIF/WebP deltas correctly within caps. If blocked, report fixture and cause; do not ship a prefix-only substitute. |
| C. Pure selection | Implement planner, candidate metrics, deduplication, tie breaks, fallback reasons and synthetic tests. | Freeze calibrated thresholds and held-out set before comparison. |
| D. Renderer | Integrate budgeted read/decode, shared final encoder, cancellation and resource admission. | Both animation and video pass adversarial tests in worker sandbox; still path remains cheap. |
| E. Distributed contract | Implement lease accounting, profile capability, job fencing, backfill, protocol docs and stale-URL handling. | Real MySQL concurrent scheduling/upgrade tests and authenticated browser checks pass. |
| F. Full validation | Run comparative quality and load suite, release simulations and rollback rehearsal. | All gates below pass and report lists remaining limitations. |
| G. Production | Coordinated rollout with backups, canary, read-only smoke checks and backfill observation. | Healthy workers and services, verified posters, aggregate outcomes and cleanup; no private source access outside authorized path. |

## 7. Verification matrix and acceptance thresholds

### Fixtures and quality

Build a reproducible fixture generator and machine-readable manifest (source type, timing, expected good/bad intervals, selected frame reference, difficulty, hash, generator versions). Use original synthetic or rights-cleared media; no customer content. Test the **published decoded WebP**, not just an internal index. Use color blocks, moving shapes and independent pixel comparisons with lossy tolerances to identify the chosen interval without relying on renderer logs.

- Mandatory animation cases: transparent/black/white intro, fade, tiny moving region, palette and disposal changes, GIF previous/background, WebP alpha blend/no-blend, variable delays, first and last partial rectangles, short two-frame and all-identical sequences, static files sharing the same MIME, APNG and timed AVIF. Include legitimate dark scenes and white logos to catch false rejection.
- Mandatory video cases: ≥60 s with ≥5 s black intro, long static title then action, fade, blank middle and end, faststart and tail `moov`, VFR, rotation, non-square pixels, B-frames, short clip, VP8/VP9 cues, attached cover art, uniform video. For each indexed container include a seekable fixture larger than the byte cap with useful content outside the prefix and feasible GOPs.
- Degraded/adversarial: missing cues, fragmented MP4, oversized index, long GOP, high bitrate, missing duration, malformed offsets, invalid delays, truncated data, huge canvas, decompression bomb, ignored ranges, disconnected streams, wrong totals, cancellation mid-decode and source replacement between requests. Assert explicit outcome and resource counters, not a generic pass on any error.
- **100%** of feasible mandatory fixtures must produce a valid poster in an allowed interval. For indexed fixtures with sufficient duration and budget, demonstrate at least three distinct actual presentation points spanning the first, middle and last thirds. For valid all-uniform or single-frame inputs require success, not artificial diversity. No retry for a valid degraded poster.
- Held-out review: ≥30 animated images and ≥30 videos, balanced across formats, reviewed blind by two people against the old method with randomized order. Score blank/invalid, representative, clarity, and preference including ties. Resolve disagreements with a third review. Require ≥95% usable in each class, ≥90% reduction in avoidable blank posters on a challenge subset containing ≥10 old failures per class, and ≤5% clearly worse per class. Publish counts, ties, exclusions and examples; do not tune on the holdout.

### Reliability, performance and integration

- Unit/property tests: planner handles zero/invalid timescales, duplicate intervals and very large offsets; ranking stable across repeated runs; budget reservations never exceed caps; no transparent RGB affects scores. Frame decode order must not change the winner except defined ties.
- Provider integration: run isolated S3 and Drive-compatible origins with logged ranges, forced latency/errors and strict read accounting. Test simultaneous range reservations at the limit against real MySQL with two API instances, expired/reissued leases and failed streams. No access after revoke, no provider secrets in worker input or output.
- Scheduler/storage: automatic uploads/imports, backfill restart after partial scan, old worker priority exclusion, external-only availability, fallback after pause, persisted hit, damaged output repair, low disk, logout, owner isolation, trash/restore and changed source. Ensure no old profile or stale job can overwrite a newer output.
- Load: same fixture order and machine for old/new, pinned Docker image and CPU/RAM limits, ≥3 runs and ≥100 attempts per class. Include concurrent three-image/one-video load for 30 min. Report p50/p95, success and fallback counts, peak working set, bytes, CPU and queue drain time. Zero OOM, orphan subprocesses, lease expirations caused by starvation, or cap violations. On local deterministic origin with 25 ms per request target p95 ≤5 s animation and ≤10 s video for ordinary fixtures; still p95 regression ≤10% or 10 ms, whichever allowance is greater. Separate stress results and remote latency from ordinary fixtures.
- Run backend and frontend core/AI suites and builds, Docker core/AI E2E, deployment media checks, release simulations and Compose validation. Repeat Phase 2 delivery and browser benchmarks: zero original reads for durable hits, zero repeat thumbnail requests for within-budget warm remounts, no bytes on authenticated `304`, no meaningful warm delivery regression (p95 ≤10% above paired baseline). Verify actual grid/list, gallery, albums and preview poster rendering on desktop and mobile viewport.

## 8. Release, rollback and evidence

Before promotion record both commit SHAs, schema delta, pending/active job counts, active external capabilities, expected backfill byte cost, database and volume snapshots, prior image digests and tested restore instructions. Validate the built-in worker alone and external-first routing in staging. Use controlled authorized fixtures for production smoke; never create or inspect user media without permission.

Pause rollout on any privacy/lease violation, stale publication, worker crash, quota breach, unbounded download, unexpected blank mandatory fixture or sustained loss of foreground availability. Stop new claims/backfill and cleanup, drain or cancel leases, preserve diagnostic counters, then restore the matched API, worker, schema and derivative state using the rehearsed procedure. Preserve unrelated writes since cutover: a full database restore is only safe under a write freeze or with an approved replay plan. Recheck readiness, authentication, worker heartbeat, old-profile delivery and active uploads. The Phase 2 cache flags do **not** roll back frame selection.

Attach the final evidence to a follow-up report in `docs/`: reproducible commands and fixture manifest, before/after quality and timing tables, resource and network counters, degraded cases, dependency and security review, upgrade/backfill outcome, rollback rehearsal and smoke results. Mark the checklist complete only after those artifacts exist.
