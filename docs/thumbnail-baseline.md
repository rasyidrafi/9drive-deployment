# Legacy thumbnail baseline

Measured: 2026-12-25 (UTC run `04:01:33Z`–`04:05:30Z`)

- Deployment superproject commit: `5290bf08d038a107eae8e52752b6b04881fe5f74`
- 9Drive submodule commit: `95c22953e88b38e88a6c48cfda97493ffe9b2064`
- Subject measured: legacy authenticated `GET /files/:id/thumbnail` path at that commit: Express auth/session + file lookup, `thumbnail-cache.ts` disk cache, `thumbnail.ts` Sharp/FFmpeg rendering, and the `private, no-store` HTTP response. The legacy modules have since been removed from the working tree; all measurements used sources exported from the commit above, not the current checkout.
- Status: baseline is captured. There are no benchmark scripts committed to the repository, because those scripts exercised the removed legacy modules. Reproduction notes are below.

## Environment and isolation

| Item | Value |
| --- | --- |
| Backend image | Built from exported `backend/` at submodule commit `95c2295` (`Dockerfile`, Node `v24.24.0`, FFmpeg `9.1`, Sharp `0.34.5` / libvips `8.17.3`) |
| Frontend | Not started; no browser measurement in this run |
| Database | Disposable `mysql:8.4` (`8.4.13`) with tmpfs data directory; 27 migrations from the commit applied on a fresh schema |
| Storage provider | Synthetic S3-compatible HTTP stub on the same isolated Docker network (fixture bucket, path-style GET/PUT/HEAD/ListObjectsV2, byte Range/206, request/byte counters). Not real S3, Google Drive, or production credentials |
| Network | Disposable Docker `--internal` network; no external egress, no production resources, no host mounts |
| Backend cache | Ephemeral container path `/tmp/derived-baseline`; default cache settings (5,000 entries, 512 MiB, 7-day idle TTL, 8 MiB max entry) |
| Fixture secrets | Test-only values passed inline to the disposable stack; no real credentials or file contents were read or logged |
| Client timing | Node `fetch` inside the backend container; elapsed time is request start through full response body read |
| Percentiles | Nearest-rank p50/p95 of sorted samples |

All Docker containers and the network for this run were removed after measurement. Temporary scripts and raw JSON lived outside the repository and are not part of the change.

## Fixtures and workload

Synthetic fixtures were generated inside the baseline backend container (Sharp raw-pixel images, FFmpeg `testsrc2` videos). No production or private files were used.

| Fixture | MIME | Kind | Dimensions | Bytes |
| --- | --- | --- | --- | ---: |
| `photo-1600x1200.jpg` | `image/jpeg` | image | 1600x1200 | 1,096,899 |
| `photo-1200x900.png` | `image/png` | image | 1200x900 | 3,246,714 |
| `photo-1000x1000.webp` | `image/webp` | image | 1000x1000 | 661,476 |
| `photo-640x480.gif` | `image/gif` | image | 640x480 | 186,853 |
| `photo-800x600.avif` | `image/avif` | image | 800x600 | 422,364 |
| `photo-small-200x150.jpg` | `image/jpeg` | image | 200x150 | 18,380 |
| `photo-large-3000x2000.jpg` | `image/jpeg` | image | 3000x2000 | 3,057,534 |
| `photo-cap-320x240.jpg` | `image/jpeg` | image | 320x240 | 34,458 |
| `video-faststart.mp4` | `video/mp4` | video | 640x480, H.264, +faststart | 99,625 |
| `video-tail-moov.mp4` | `video/mp4` | video | 1280x720, H.264, moov at EOF | 4,090,767 |
| `video-clip.mov` | `video/quicktime` | video | 320x240, H.264 | 36,184 |
| `video-clip.webm` | `video/webm` | video | 320x240, VP9 | 37,637 |

The `video-tail-moov.mp4` fixture was verified to have no `moov` box in its first 512 KiB and a complete `moov` ending at EOF. Main workload: 54 image file rows (9 rows for each of 6 image fixtures) and 16 video file rows (4 rows for each of 4 video fixtures) = 70 distinct cache keys, all with `mediaIndexedAt = null` for the first render. Capacity workload: 5,100 additional image rows sharing the single 320x240 JPEG source, each with a distinct file id/cache key and `mediaIndexedAt = null`.

## Results

### Cold generation (first thumbnail request per file, sequential)

70 requests: 54 images, 16 videos. All returned HTTP 200, `Content-Type: image/webp`, `Cache-Control: private, no-store`, valid WebP bytes, dimensions <= 384px, and no enlargement of the 200x150 image.

| Group | n | min ms | p50 ms | p95 ms | max ms | mean ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| All cold | 70 | 25.15 | 87.72 | 326.04 | 344.56 | 115.10 |
| Images | 54 | 25.15 | 83.80 | 192.99 | 196.39 | 103.45 |
| Videos | 16 | 83.57 | 87.72 | 344.56 | 344.56 | 154.42 |

Cold latency by fixture (p50 / p95 ms):

| Fixture | n | p50 | p95 |
| --- | ---: | ---: | ---: |
| `photo-1600x1200.jpg` | 9 | 130.01 | 153.76 |
| `photo-1200x900.png` | 9 | 79.47 | 83.80 |
| `photo-1000x1000.webp` | 9 | 133.72 | 135.98 |
| `photo-640x480.gif` | 9 | 55.14 | 57.93 |
| `photo-800x600.avif` | 9 | 191.50 | 196.39 |
| `photo-small-200x150.jpg` | 9 | 26.65 | 27.53 |
| `video-faststart.mp4` | 4 | 110.51 | 112.93 |
| `video-tail-moov.mp4` | 4 | 333.32 | 344.56 |
| `video-clip.mov` | 4 | 86.49 | 87.72 |
| `video-clip.webm` | 4 | 83.80 | 85.54 |

- Cold response bytes: all images p50 33,774 B / p95 50,234 B; videos p50 4,110 B / p95 4,644 B; all 70 p50 33,774 B / p95 50,234 B.
- Cold provider reads: 74 GETs, 74 Range requests, 55,582,262 bytes returned, 0 not-found. This matches the legacy renderer: 54 still-image full reads + 16 video head windows + 4 tail windows for the 4 tail-moov MP4 rows. No provider error/retry retries were observed.
- Cache after cold: 70 entries, 2,060,980 bytes.
- All 473 integration/assertion checks in the temporary harness passed; 0 failed, 0 skipped.

### Warm server (disk cache hit)

Three sequential rounds over the same 70 files = 210 requests:

| n | min ms | p50 ms | p95 ms | max ms | mean ms | Provider GETs | Provider bytes |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 210 | 3.28 | 3.85 | 4.85 | 9.59 | 3.97 | 0 | 0 |

Every warm response was byte-identical to its cold response, had the same headers (`Content-Type: image/webp`, `Cache-Control: private, no-store`), and made no provider request. Cache entry count and bytes were unchanged (70 entries / 2,060,980 bytes).

### Warm client

**Not measured.** No browser/frontend viewport was run in this baseline. The route at commit `95c2295` sends `Cache-Control: private, no-store`, and the legacy `PrivateThumbnail` component at that commit fetches through a three-slot client queue and revokes its object URL on unmount; therefore a browser remount cannot reuse an old response and is expected to re-request a warm server hit. The actual viewport-to-painted time, client queue wait, browser decode time, and scroll-away/back or Gallery -> preview -> Files behavior remain unmeasured by this baseline.

### Cache behavior and edge checks

All checks below were performed against fresh synthetic file rows:

| Check | Observed result |
| --- | --- |
| First capture-date enrichment (`mediaIndexedAt = null`) | Sets `mediaIndexedAt`, preserves `updatedAt`, first fetch is 1 provider GET; second fetch is a cache hit (0 provider GETs) |
| Idle TTL hit touch | Setting cache mtime to 6 days ago still serves a hit and refreshes mtime to now |
| Idle TTL expiry | Setting cache mtime to 8 days ago causes a miss, 1 provider GET, and regenerated entry |
| Rename (`PATCH /files/:id` name) | `updatedAt` changes -> new cache key -> 1 provider GET |
| Move (`PATCH /files/:id` folder) | `updatedAt` changes -> new cache key -> 1 provider GET |
| Corrupt cache entry | Non-WebP cache file is discarded and repaired after 1 provider GET; response remains valid WebP |
| Unauthenticated request | HTTP 401, 0 provider GETs |
| Other owner's file | HTTP 404, 0 provider GETs |
| Deleted/inactive file | HTTP 404, 0 provider GETs |
| Same-key concurrency, 8 simultaneous requests | 8 x HTTP 200, byte-identical, **1 provider GET**, 1 cache entry, wall 271.91 ms, request p50 268.78 ms / p95 270.66 ms, 8,594 response bytes each |
| Distinct-key saturation, 8 simultaneous requests on large images | 4 x HTTP 200 + 4 x HTTP 429 `THUMBNAIL_BUSY`; 4 provider GETs; successful p50 310.45 ms / p95 328.11 ms; rejected p50 24.75 ms / p95 25.28 ms |

No queueing was observed server-side for the saturation burst: calls beyond the four render slots were rejected with 429. The frontend's own three-slot queue was not exercised in a browser.

### Dataset >5,000 items and entry-cap eviction

A fresh backend/cache instance was seeded with 5,100 synthetic 320x240 JPEG rows (one shared source object, unique cache key per file) and requested sequentially. All 5,100 returned HTTP 200, valid WebP 320x240, no errors; all 5,100 rows were enriched (`mediaIndexedAt` set).

| Metric | Value |
| --- | ---: |
| Requests | 5,100 |
| All-request latency min / p50 / p95 / max / mean | 36.48 / 38.58 / 43.17 / 240.99 / 39.35 ms |
| First 5,000 latency min / p50 / p95 / max / mean | 36.48 / 38.58 / 43.23 / 208.53 / 39.32 ms |
| Request 1 (first cache write / initial directory scan) | 125.08 ms |
| Request 5,001 (entry-cap eviction scan triggered) | 240.99 ms |
| Requests 5,002–5,100 p50 / p95 | 38.57 / 41.07 ms |
| Provider reads | 5,100 GETs, 175,735,800 bytes, 0 not-found |
| Response bytes | 40,534 B each |
| Cache before fill | 0 entries / 0 bytes |
| Cache after fill | 4,849 entries / 196,549,366 bytes (187.4 MiB); max entry 40,534 B |
| Cache after re-fetching evicted oldest row | 4,850 entries / 196,589,900 bytes |
| Re-fetch evicted oldest row | HTTP 200, 1 provider GET, 37.57 ms |
| Warm sample: last 50 cached rows | p50 3.60 ms / p95 4.19 ms; 0 provider GETs |

The 5,000-entry cap was enforced. At request 5,001 the eviction scan removed oldest entries to the internal 95% target (4,750 entries), after which the remaining requests left 4,849 entries; the 512 MiB byte cap was not reached. The eviction-trigger request is the largest observed outlier (240.99 ms), consistent with the miss path awaiting persistence and a directory scan; the single sample is noisy (other transient outliers also appear, e.g. 208.53 ms at request 4,555).

## Coverage and limitations

- **Measured:** cold first-miss HTTP generation for 54 still images and 16 videos (10 fixture formats/containers), warm disk-cache hits, response headers/bytes, provider read/range/byte counts, cache entry/byte counts, 5,100-item cache-cap eviction, capture-date enrichment key preservation, idle TTL touch/expiry, rename/move invalidation, corrupt-cache fail-open repair, auth/owner/active checks, same-key request coalescing, and distinct-key four-slot saturation.
- **Unmeasured / unavailable:** browser warm-client remount, viewport-to-painted thumbnails, client queue wait, browser decode counts, device/viewport/network variations, Gallery scroll-away/back, preview strip, and Files refresh. Queue wait in this run was only the single-client sequential case plus the 8-request saturation burst.
- **Decode count:** not instrumented inside the renderer. It is inferred from provider GETs and the known code path: one Sharp decode/WebP encode per image miss, one FFmpeg frame decode plus Sharp WebP encode per video miss; coalesced same-key requests performed one provider read and one render.
- **Fixtures:** the cold fixtures are synthetic patterned/noise images and `testsrc2` videos; the 5,100 main rows share one 320x240 JPEG source, so this measures cache-key/entry behavior rather than a diverse >5,000-file library's storage distribution. No EXIF capture date was present in the enrichment fixture (only the `mediaIndexedAt`/`updatedAt` preservation path was verified). Not covered: HEIC/HEIF, animated GIF multi-frame behavior, >16 MiB or malformed inputs, non-faststart MOV, Google Drive provider, provider retry/error paths, cache-disabled mode, disk-full/I/O failures, or multi-process/multi-backend races.
- **Environment:** single run on a shared 8-CPU host without container CPU/memory limits; absolute timings are not production latency numbers. The storage endpoint was a local synthetic S3 stub with negligible network latency, so these numbers isolate local HTTP/DB/cache/decode costs and are not a storage-provider throughput benchmark.
- **Smoke scope:** the isolated harness was a temporary in-container HTTP/DB/provider smoke against the commit's backend image. It was not the full Compose/browser `e2e/run.sh` suite, and it did not test migration from a populated pre-existing database or application rollback.

## Reproduction notes

No scripts are kept in the repository because they referenced the removed legacy renderer. To reproduce on an isolated host without touching the shared checkout or production:

1. Export the exact old source into a temporary directory with read-only git commands (no `checkout`/`reset`):
   ```bash
   rm -rf /tmp/9drive-thumb-baseline && mkdir -p /tmp/9drive-thumb-baseline
   git -C 9drive archive 95c22953e88b38e88a6c48cfda97493ffe9b2064 | tar -x -C /tmp/9drive-thumb-baseline
   # Alternative for individual old files:
   git -C 9drive show 95c22953e88b38e88a6c48cfda97493ffe9b2064:backend/src/modules/files/thumbnail-cache.ts > /tmp/thumbnail-cache.ts
   git -C 9drive show 95c22953e88b38e88a6c48cfda97493ffe9b2064:backend/src/modules/files/thumbnail.ts > /tmp/thumbnail.ts
   ```
   The exported tree must contain `backend/src/modules/files/thumbnail.ts`, `thumbnail-cache.ts`, `thumbnail-media.ts`, `file.routes.ts`, and `capture-date.ts`; current tree has removed them.
2. Build the baseline backend image from the exported tree:
   ```bash
   cd /tmp/9drive-thumb-baseline/backend
   docker build -t 9drive-thumb-baseline:95c2295 .
   ```
3. Start disposable isolated services on a unique `docker network create --internal` network: `mysql:8.4` with `--tmpfs /var/lib/mysql` and fixture-only credentials, a synthetic S3-compatible HTTP stub (fixture bucket; `HEAD /bucket`, `ListObjectsV2`, `PUT /bucket/key`, `GET /bucket/key` with Range/206 and `Content-Range`; counters for GET-object count, range count, and bytes), and the baseline backend image with:
   - `DATABASE_URL` pointing only at the disposable MySQL container;
   - random fixture values for `JWT_ACCESS_SECRET` and `TOKEN_ENCRYPTION_KEY`;
   - `THUMBNAIL_CACHE_DIR=/tmp/derived-baseline`, default cache limits, `ALLOW_REGISTRATION=true`;
   - no host mounts and no host port exposure.
   The container's normal startup runs `prisma migrate deploy` (27 migrations) before starting the API; wait for `GET /ready` = 200.
4. From inside the backend container (or a disposable sibling on the network), run a temporary Node harness:
   - Generate fixtures with the dimensions/formats and deterministic raw-pixel/`testsrc2` parameters in the fixture table above; upload each object to the stub. Register two fixture users via `POST /auth/register`, connect the fixture S3 account via `POST /connected-accounts/s3`, and seed file rows directly through Prisma with the exact MIME/size/`mediaIndexedAt=null` values above.
   - Cold: request each of the 70 rows sequentially with the owner bearer token, measure full-body latency, validate WebP/dimensions/headers, and snapshot stub counters + cache directory entry count/bytes.
   - Warm server: request the same 70 rows for 3 rounds, verify hash/bytes/headers match cold, and verify stub counters do not advance.
   - Behavior/smoke: use fresh rows for capture-date first enrichment (`mediaIndexedAt` set, `updatedAt` preserved, second fetch cached), mtime 6-day hit/touch and 8-day expiry, rename and move via `PATCH /files/:id`, corrupt cache entry, missing auth/other owner/deleted file (401/404 with 0 provider reads), 8 concurrent same-key requests (expect 8x200 and 1 provider GET), and 8 concurrent distinct large-image requests (expect 4x200 + 4x429 `THUMBNAIL_BUSY` with 4 provider GETs).
   - Capacity: restart the backend with an empty `/tmp/derived-baseline` (or fresh container) and seed 5,100 rows keyed to the shared 320x240 JPEG fixture; request sequentially, record per-request latency, stub counters, cache entries/bytes after fill, re-fetch the oldest evicted row, and sample the last 50 warm hits.
   - Compute nearest-rank p50/p95 from raw samples; emit only counts/timings/dimensions/headers, never file bytes, tokens, or credentials.
5. Cleanup with `docker rm -f` for only the unique disposable containers and `docker network rm` for the unique network. The recorded run used no external egress during service execution and no production data.
