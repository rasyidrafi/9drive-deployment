# 9Drive — Media preview and video streaming

**Status:** Implementation and validation. The audit below describes the pre-change baseline. The checklists include rollout and production verification; they are not a production sign-off.

## Implementation map

- [Browser E2E coverage](media-e2e.md): 12 isolated Chromium tests including HLS, seek, renewal and revocation. [Viewer diagnostics](../9drive/docs/media-metrics.md) are opt-in. Enable `RENDITION_METRICS=true` for worker time/bytes summaries without identifiers. The default global cache budget is 20 GiB. `RENDITION_ACCOUNT_MAX_BYTES` sets an additional per-connected-account soft limit (zero disables it); active pins and grace periods take precedence.
- Player: `@videojs/react` 10.10.0 (Apache-2.0) controls a native video element. `hls.js` 1.7.5 is loaded for adaptive HLS on MSE browsers; Safari uses native HLS. See [live Drive checks](../todo.md).
- [Deployment](rendition-deployment.md) and [worker lifecycle](rendition-worker.md): use the two worker services and private shared volume. Without `RENDITION_ROOT` the API selects originals. Only enable backfill deliberately.
- Fresh database: run the current Prisma migrations. Preview access uses short-lived signed capabilities bound to a live login session and source version; there is no `file_preview_tokens` table or legacy lookup. Do not apply this fresh-install migration history to an existing installation.
- Private `POST /files/:id/preview-token` returns `path`, `version` and optional `driveUrl` or [directUrl](direct-playback.md). Authenticated `GET /files/:id/medium?v=<thumbnailVersion>` delivers WebP, `202` while pending, or `404` when the original is required.
- Both private and share preview URLs accept `/media.json` and relative artifact names. Each playlist, segment, poster and image is reauthorized. A share never receives a presigned original or a Google file ID.
- Large fast-start MP4s can be classified from a 2 MiB prefix. Remux, unsupported media, high bitrate and optional storyboards can require a complete worker-side source read. This is independent of browser Range playback. Enable `RENDITION_STORYBOARD=true` only if that additional bandwidth is acceptable.
- Optional edge delivery: deploy `ops/media/edge.mjs` as a same-origin Cloudflare Worker on **both** `/api/files/preview/*` and `/api/public/files/*` with the API behind `/api`. Never expose the synthetic `/api/files/preview/_edge/*` keys outside the worker. Disable URL logging and any other cache rules for these routes. Each cache lookup first performs an uncached HEAD against the authorized origin. Only versioned derivative responses up to 16 MiB are cached for one hour; originals, manifests and Range requests pass through. Disable the routes and purge the cache to roll back. Run `node --test ops/media/edge.test.mjs` before enabling it. Origin revocation still applies on warm hits.

**Goal:** Show useful content immediately when a user opens a photo or video. Deliver only the resolution and bitrate they need, keep playback reliable across storage providers, and never modify the original to produce a preview.

## Decisions

| Area | Decision |
| --- | --- |
| Viewer | Shared React components with Folio controls across All Files, Gallery and public previews |
| Images | Cached 384px thumbnail → 1600px WebP → original on deep zoom or explicit request |
| Video player | Video.js 10 with native HTML5 playback, native HLS where supported and hls.js on compatible Media Source Extensions browsers |
| Delivery | HTTP byte ranges for compatible originals, fast-start remux when useful, adaptive HLS on demand |
| Encoding | FFprobe for inspection; FFmpeg for remux and H.264/AAC fragmented MP4 renditions |
| Google Drive | Backend OAuth streaming by default; optional Google player for eligible private viewers |
| Storage | Configurable private derivative storage, separate from originals; versioned caches with eviction |
| Infrastructure | Extend existing media jobs; isolate expensive video encoding from thumbnail and compression work |

## Audit baseline

Paths below are relative to `9drive/` unless indicated. These are code findings, not production latency measurements. The baseline run of `node --import tsx --test tests/s3-upload-streaming.test.ts` in `9drive/backend/` passed all 13 tests. This verifies mocked cases, not actual provider performance.

| Area | Current behavior and consequence | Evidence |
| --- | --- | --- |
| Private preview | Each open requests a token, checks ownership, writes a token row, then requests the original through the backend. A new range request after the 10-minute expiry can fail mid-session. | `backend/src/modules/files/file.routes.ts:23–31,366–375` |
| Images | Viewer waits for original load and decode. Cached thumbnail is a failure fallback rather than an immediate placeholder. Directional prefetch covers thumbnails only. | `frontend/src/components/drive/MediaViewer.tsx:114–130,227–346` |
| Image processing | The media profile produces 384px WebP. AI code also processes 1536px previews; reuse rendering techniques without requiring the optional AI service. | `backend/src/modules/media/profile.ts`, `media-renderer/renderer.ts`, `ai/still-preview.ts` under `backend/src/modules/` |
| Video | Native `<video preload="metadata">` plays the original. Metadata readiness is not first frame. Private playback errors can replace the player with a still. Public preview has a separate player. | `frontend/src/components/drive/MediaViewer.tsx:315–339`, `frontend/src/pages/PublicFilePage.tsx:28–62` |
| S3 | Proxies `Range` to `GetObject`, pipes the response with backpressure, aborts on disconnect, handles `206`, `416` and Filen partial `200` with `Content-Range`. A provider ignoring Range can still return a full `200`. | `backend/src/modules/s3/s3.service.ts:285–327`, `backend/tests/s3-upload-streaming.test.ts` |
| Drive | OAuth `alt=media` forwards Range for binary files. Manual reader ignores `res.write()` backpressure and does not abort upstream fetch on disconnect. | `backend/src/modules/files/stream-google-file.ts:31–76` |
| Public access | Share routes forward Range to the same provider streaming layer. Preserve share authorization independently of private login. | `backend/src/modules/public/public.routes.ts:30–39`, `backend/src/modules/files/stream-file.ts` |
| Deployment | Proxy buffering is already disabled in frontend Nginx and the outer example. Media and compression workers exist. Compressor uses `+faststart` on one output path, not on arbitrary uploaded originals. | `frontend/nginx.conf`, repository-root `nginx/9drive.conf.example` and `docker-compose.yml`, `backend/src/modules/compressor/video.ts:339` |

**Conclusion:** Playback does not inherently wait for a complete S3 download. A browser can start and seek using byte ranges, but an open-ended range may still transfer substantial data. Range support does not lower bitrate, fix unsupported codecs or move MP4 metadata. A 40 Mbps HEVC original remains a 40 Mbps HEVC stream. Replacing controls alone will not fix this.

## Delivery architecture

```text
All Files / Gallery / Public share
             │
       Shared viewer
             │
       Authorized media API
             ├── Thumbnail / poster ─────────┐
             ├── Medium image ───────────────┤
             ├── Playback session            │
             │     ├── Original → S3 / Drive │
             │     ├── Remux / HLS ─────────┤
             │     └── Optional Drive iframe│
             │                               ▼
             └── Deduplicated jobs → Private derivative storage
                       ├── Media worker: images, posters, frames
                       └── Transcode worker: probe, remux, HLS
```

Keep original-file compression separate from all preview jobs. Reuse the existing job and worker patterns before introducing another queue service. See [media worker protocol](media-worker-protocol.md), [thumbnail generation](smart-thumbnail-generation.md) and [compression worker](file-compression-worker.md).

### Shared delivery and access rules

- Authorize the file or share before resolving any source. Return available sources, readiness, media metadata, expiry and retry information. Keep provider credentials server-side. Use separate private and share authorization adapters with the same player.
- Use a renewable playback session scoped to the file, source version, permitted resources and user or share. Refresh before expiry and recover once on expiry, restoring time, play/pause state and selected quality. Do not silently renew revoked access or write a database token for every segment.
- Protect master and variant playlists, initialization files, segments, posters and images. A signed query on `master.m3u8` is not inherited by relative playlist URLs. Use scoped same-origin cookies or sign every referenced resource, including for native Safari HLS. Avoid logging bearer URLs. Bound revocation delay for signed links.
- Key derivatives by tenant/account, file ID, immutable source version and rendition profile version. Deduplicate jobs for that key. Never publish stale work after replacement. Invalidate thumbnails, previews, posters, remuxes and HLS together. Revoke delivery on deletion, account disconnect or share revocation; clean up unreferenced artifacts according to retention policy.
- Keep personal media out of shared public caches. Bound browser memory, release object URLs and clear leases on identity changes. Evict regenerable derivatives by storage budget and recency, retaining active playback resources. Never evict originals.

## Phase 1 — Instant media preview and reliable transport

**Outcome:** No blank wait when a thumbnail exists, no abandoned Drive downloads, and no interruption at the current token boundary.

- [ ] Instrument the existing path before changing it: click, viewer paint, thumbnail paint, token latency, provider time to first byte, bytes transferred, image decode, video first frame, seek and stalls.
- [x] Acquire the current thumbnail lease immediately and load higher-resolution media concurrently.
- [x] Crossfade after image decode, retain pan/zoom, support reduced motion, video posters and retry.
- [x] Cancel stale requests and release leases, listeners and video resources on navigation, close, logout or invalidation.
- [x] Stream Drive with backpressure and cancellation; test disconnects during header wait and transfer.
- [x] Renew private playback at nine minutes and preserve seek position. Honor share and session revocation.
- [ ] Verify actual deployed proxies and providers with bounded, suffix and open-ended ranges, ignored Range, unsatisfiable requests, seeks and cancellation. Do not mislabel a full `200` as partial.

**Exit checks:** Rapid next/previous never displays another file's image. A cached thumbnail appears while the original is artificially delayed. Closing stops upstream reads. A long video can seek after 10 minutes; revoked access cannot renew. Record baseline and post-change p50/p95.

## Phase 2 — Shared video player

**Outcome:** Consistent accessible controls for direct streams now and HLS later.

- [ ] Verify Video.js 10 maintenance, license, React 19 compatibility, bundling and supported browser versions. Pin compatible Video.js 10 and hls.js versions. Lazy-load the player and HLS engine so browsing photos does not pay their full cost.
- [x] Share `VideoPlayer` across private and public viewers, with native playback, HLS, Drive and browser fallback.
- [x] Folio controls for playback, seeking, volume, fullscreen, picture-in-picture, speed, retry, download and navigation.
- [x] Keyboard and touch controls, screen-reader labels and local WebVTT subtitles. Verify touch behavior on real devices before sign-off.
- [x] Resume per user and source version, reset near completion and never persist public playback.
- [x] Distinguish Original source selection from adaptive quality. Surface errors with recovery actions.

### Google Drive player policy

For eligible authenticated Google files, provide an optional backend-resolved embed URL:

```text
https://drive.google.com/file/d/{providerFileId}/preview
```

`GET /files/:id/view-url` currently returns a normal Drive link, not an embed URL. Keep it for **Open in Google Drive**. Restrict the iframe host in the applicable content security policy and allow fullscreen/playback as needed.

**Auto:** ready compatible 9Drive HLS → compatible direct stream or remux → recovery options. If direct playback fails, offer Google Drive Player, preparation of a compatible rendition, retry, Open in Drive and download as permitted. Source menu: Auto, 9Drive Player, Google Drive Player and Original. An optional account preference may prioritize Drive to reduce relay bandwidth.

The iframe uses the browser's Google session, not backend OAuth. A different signed-in account, blocked third-party cookies, processing delays or Drive permissions can prevent playback. Cross-origin restrictions mean iframe load is not proof of playback and failures, position and quality cannot be read reliably. Always expose **Play with 9Drive** outside the iframe; do not depend on automatic iframe failure detection. Never call `/public-permission` to make embedding work. Do not expose Drive identifiers or require Google login on ordinary 9Drive public shares.

**Exit checks:** Test Chrome, Firefox, Safari/iOS and Android, keyboard-only controls, unsupported codecs, offline/retry, viewer navigation, public embeds, Drive signed out/wrong account and a failed iframe with manual recovery.

## Phase 3 — Optimized image delivery

**Outcome:** Normal viewing no longer requires downloading a large original.

| Rendition | Long edge | Illustrative size | Use |
| --- | ---: | ---: | --- |
| Thumbnail | 384px | 10–50 KB | Grid and instant viewer placeholder |
| Preview | 1600px | 100–500 KB | Normal viewer and fullscreen |
| Original | Source | 1–50+ MB | Deep zoom, explicit original, download |

Sizes depend on content and encoding. Start with 1600px, then evaluate 2048px on high-density screens using measured transfer and visual quality.

- [x] Generate versioned 1600px WebP with orientation, alpha, metadata stripping and animation handling in a dedicated worker.
- [x] Authorize private and share previews, reuse small originals and bound retries while processing.
- [x] Load originals on request, zoom or fallback; keep original download separate.
- [x] Prefetch one adjacent medium image with cancellation, data-saver handling and a bounded memory cache.
- [x] Add optional deduplicated backfill, active-view priority, quotas, eviction, versioning and cleanup.

**Exit checks:** With a ready rendition, a normal open of a large photo transfers no original bytes. Deep zoom upgrades once. Verify portrait/EXIF, HEIC, transparency, animation, small files, disconnected provider, replacement, logout and fast album navigation.

## Phase 4 — Adaptive video streaming

**Outcome:** High-bitrate and unsupported videos have a playable alternative without transcoding every upload.

### Source selection

Inspect container, video/audio codec and profile, pixel format, resolution, rotation, duration, bitrate and keyframe/metadata placement with FFprobe. Combine this with browser capability checks and actual playback errors. Do not decide from extension or file size alone.

| Condition | Action |
| --- | --- |
| Compatible short or modest-bitrate MP4 | Use HTTP Range immediately; no transcode by default |
| Compatible MP4 with metadata at end | Consider fast-start remux when startup suffers |
| Unsupported container, compatible tracks | Remux to browser-compatible MP4 when feasible |
| High bitrate, 4K, frequent buffering or repeated views | Prioritize adaptive HLS; allow compatible original while preparing |
| Unsupported codec, e.g. HEVC on some clients | Queue compatible H.264/AAC output; show processing and alternatives |
| Never opened | Avoid full-ladder encoding by default |
| HLS already ready | Prefer adaptive playback in Auto; preserve explicit Original choice |

For a compatible MP4, a non-destructive remux can move the `moov` metadata to the front without re-encoding:

```bash
ffmpeg -i input.mp4 -c copy -movflags +faststart preview.mp4
```

This still reads and writes media and does not solve codec or bitrate problems. Write a separate derivative, never overwrite the source.

### Encoding profile

Use HLS VOD with a `master.m3u8`, variant playlists, H.264 video, AAC audio, fragmented MP4 initialization files and approximately four-second segments. Align closed GOPs/keyframes across variants for safe switching. Preserve aspect ratio, avoid upscaling and handle silent videos. Start with **480p and 720p** where appropriate. Add 360p for slower networks and 1080p for demand; do not generate duplicates for small sources.

| Height | Initial target video bitrate | Rollout |
| ---: | ---: | --- |
| 360p | 600 Kbps | Optional low-bandwidth tier |
| 480p | 1.2 Mbps | Initial |
| 720p | 2.5 Mbps | Initial |
| 1080p | 5 Mbps | Optional high-quality tier |
| Original | Source bitrate | Separate direct source when compatible |

One hour at 1.2 + 2.5 + 5 Mbps costs about **3.92 GB** of extra video alone (0.54 + 1.13 + 2.25 GB), before audio and packaging. Budget storage, source egress, CPU and temporary disk before enabling backfill. Do not encode the entire library by default.

```text
media/{tenant}/{fileId}/{sourceVersion}/{profileVersion}/
  poster.webp
  preview.webp
  preview.mp4                  # optional remux
  hls/master.m3u8
  hls/480p/playlist.m3u8
  hls/480p/init.mp4
  hls/480p/segment-0001.m4s
  hls/720p/playlist.m3u8
  hls/720p/init.mp4
  hls/720p/segment-0001.m4s
```

### Implementation checklist

- [ ] Add versioned probe metadata and rendition states: missing, queued, processing, ready, failed and stale. Deduplicate concurrent opens, use bounded retries and surface progress or retry guidance.
- [x] Isolate FFmpeg with resource limits, scratch watchdog and crash recovery. Use an external volume quota for a hard disk cap.
- [x] Remux and encode on demand. Do not interrupt a healthy direct stream. Retry failed playback when a compatible rendition appears.
- [x] Validate staged tracks, playlists and segments, recheck source version and atomically publish.
- [x] Authorize all child resources and verify byte ranges, expiry and revocation.
- [x] Native HLS, hls.js, adaptive/manual qualities where supported and bounded recovery.

**Exit checks:** Under throttling, verify adaptive downshift and recovery, seek across variants, long playback with renewal, audio sync, silent and rotated videos, source replacement during encode, failed job retry, denied cross-user segment access and revoked shares. Confirm no duplicate encodes for concurrent opens.

## Phase 5 — Advanced optimization

**Outcome:** Reduce relay costs and improve playback at scale, with opt-in features driven by measurements.

- [ ] **Direct S3:** After authorization, offer short-lived presigned GET URLs only for compatible, reachable providers. Verify CORS, Range, MIME, expiry and seek renewal. Keep proxy fallback for Filen and any incompatible or private endpoint. Never expose credentials.
- [x] **CDN:** Same-origin optional edge worker with per-hit origin authorization; tested locally with a mocked edge cache.
- [ ] **GPU:** Benchmark optional hardware encoding against CPU for quality, throughput, cost and compatibility. Retain CPU fallback and resource limits.
- [x] **Timeline previews:** Optional WebP sprites and WebVTT cue maps. The extra decoding pass is disabled by default.
- [ ] **Cache policy:** Tune eviction by recency, size, regeneration cost, account budgets and active sessions. Monitor orphan and temporary storage cleanup.
- [ ] **Analytics:** Track startup, buffer events, source failures, quality switches, egress, queue time, encode cost and cache hit rate without collecting tokens, raw URLs or filenames.
- [x] **Account preferences:** Auto, bandwidth-saving, original-quality and eligible Google-player preferences, with proxy recovery.

**Exit checks:** Compare proxy and direct delivery per provider, verify CDN isolation, confirm worker saturation does not slow thumbnails, and validate rollback to proxy plus CPU-only operation.

## Performance targets and validation

These are proposed targets, **not measured results or guarantees**. Establish reproducible device, network, file and cache conditions first. Report p50 and p95 separately for S3 and Drive, public and private, cold and warm, desktop and mobile. Use a consistent reference network for comparisons.

| Metric | Initial target |
| --- | ---: |
| Click → viewer paint | <100 ms |
| Click → cached thumbnail or poster visible | <100 ms thumbnail / <200 ms poster |
| Warm medium image displayed | <300 ms |
| Medium image on reference network | <1 s |
| Prefetched next image displayed | <100 ms |
| Play → direct first rendered frame | <2 s |
| Play → warm HLS first rendered frame | <1.5 s |
| Seek → resumed frame | <1 s |
| Rebuffer time / active viewing time, excluding startup and deliberate seeks | <1% |

Measure actual frame presentation where available, not `loadedmetadata`. Separate user delay before pressing Play from network startup. Capture request waterfalls and bytes for a large photo, fast-start and tail-metadata MP4, high-bitrate 4K, unsupported codec and a long video. Test both warm and missing derivatives, slow networks and rapid navigation.

## Rollout and rollback

1. Ship instrumentation and phase 1 first. Compare baseline before enabling the shared player.
2. Roll out phases 2 and 3 behind independent flags. Retain native playback and original-image fallback. Start image backfill at low concurrency.
3. Enable phase 4 for a small cohort with explicit storage and worker budgets. Monitor failures, queue depth, startup, stalls, provider bytes and storage growth before expanding.
4. Enable phase 5 optimizations individually by provider and account. Disable a failing delivery path without invalidating working originals.
5. On rollback, stop scheduling new expensive jobs, drain or cancel existing jobs safely, retain access checks and fall back to compatible authenticated originals. Do not delete source files or make private content public.
