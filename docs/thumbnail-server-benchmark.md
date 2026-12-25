# Standalone backend thumbnail delivery benchmark

Measured: 2026-12-25 (`04:49:25Z` result timestamp)

- **Phase 1 baseline:** 9Drive commit `60f614a9a7b5560af40e33b4f68d3929cd76ddc8`, exported with `git archive` into a temporary directory (no checkout/reset of the shared working tree).
- **Status:** Phase 1 and Phase 2 measured independently. See the [optimized results](#phase-2-results).
- **Scope:** warm persisted-thumbnail HTTP delivery only. Generation, worker scheduling, browser caching and viewport paint are out of scope here. No production data, credentials, cloud providers or host mounts were used.

## Files and isolation

The benchmark lives in `9drive/backend/benchmarks/`:

- `thumbnail-delivery-benchmark.sh` exports a git ref (or copies the current backend working tree) into a temporary directory, builds a throwaway backend image from that export, starts disposable MySQL 8.4 on a unique `--internal` Docker network, runs migrations and the harness, then removes its containers, network, image and temporary directory.
- `thumbnail-delivery-benchmark.mjs` runs inside the backend image via stdin (no host mount), seeds synthetic data through Prisma, and drives the actual Express app over loopback HTTP. It does not call `startExtensions()`, so no media worker, queue sweep or cleanup task runs during measurement.

Isolation details:

| Item | Value |
| --- | --- |
| Backend image | Built from exported `backend/` at `60f614a`; Node `v24.24.0`, Sharp `0.34.5`, Alpine FFmpeg installed by the image Dockerfile |
| Database | Disposable `mysql:8.4` container with `--tmpfs /var/lib/mysql`; fresh schema with all migrations from the exported commit applied |
| Network | Disposable Docker `--internal` network with no egress and no host ports |
| Media source | Synthetic persisted WebP outputs under an ephemeral container path (`/tmp/thumb-bench-outputs`), one completed `media_jobs` row per file with matching output key and SHA-256 |
| Origin reads | An in-container loopback S3 stub is configured as each owner's storage endpoint and counts any request; zero requests were expected and observed |
| Fixture secrets | Inline fixture-only values for JWT/encryption/session/DB credentials; no production or private values |
| Client | Node HTTP/1.1 keep-alive client inside the backend container; elapsed time is request start through full response body read; percentiles are nearest-rank p50/p95 of sorted samples |
| Host | Shared 8-CPU Intel Xeon Platinum 8370C host; no container CPU/memory limits; single run |

All disposable containers, network, image and temporary export directory were removed after the run. The optional JSON report is local to the machine running the script.

## Fixtures and workload

Every file uses a synthetic 384x288 patterned image encoded as WebP quality 75 (the Phase 1 profile limits are 384px and 2 MiB). Rows use `provider = s3`, `mimeType = image/jpeg`, and already-completed durable outputs; no rendering or provider fetch is needed on a valid warm request.

| Item | Value |
| --- | ---: |
| Owners | 4 |
| Files per owner | 16 |
| Distinct files/outputs | 64 |
| Output size total | 1,443,128 B |
| Output size min / max / mean | 21,888 / 23,316 / 22,548.875 B |
| Profile version | 1 |

Each scenario runs 512 requests (8 rounds × 64 files):

1. **`warm`** — sequential unconditional `GET` with owner bearer token.
2. **`revalidate`** — sequential conditional `GET`. A response participates only when it has a validator (`ETag` or `Last-Modified`) **and** is not `Cache-Control: no-store`; otherwise it is a plain `GET` (what a compliant client cache can do). This distinguishes reusable Phase 2 validators from Phase 1's no-store responses.
3. **`concurrentOwners`** — all 4 owners issue requests simultaneously, 4 parallel request streams per owner (16 in flight total), each request using that owner's own token and file IDs. Every response body is checked against the expected SHA-256/size so a cross-owner or stale response would fail the run.

Additional probes check unauthenticated access, cross-owner access, versioned-path rejection behavior, unversioned `no-store` delivery, media-job row immutability and synthetic-origin request counts. Every response title/status/data check must pass; the script exits nonzero if a failure is recorded.

## Phase 1 results (`60f614a`)

Path measured: unversioned `/files/<id>/thumbnail` (Phase 1 has no `thumbnailVersion` DTO field or versioned revalidation contract).

### Latency and bytes

| Scenario | Requests | Concurrency | Statuses | p50 ms | p95 ms | max ms | mean ms | Body bytes | Header bytes | Total bytes | Origin reads | DB SELECTs |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `warm` | 512 | 1 | 512 × 200 | 4.632 | 8.801 | 28.623 | 5.361 | 11,545,024 | 187,392 | 11,732,416 | 0 | 1,536 |
| `revalidate` | 512 | 1 | 512 × 200 | 4.154 | 7.939 | 15.480 | 4.768 | 11,545,024 | 187,392 | 11,732,416 | 0 | 1,536 |
| `concurrentOwners` | 512 | 16 | 512 × 200 | 38.663 | 51.242 | 141.287 | 40.149 | 11,545,024 | 187,392 | 11,732,416 | 0 | 1,549 |

`concurrentOwners` wall time was 1,310.743 ms. Warm sequential wall time was 2,843.553 ms. Each Phase 1 warm response averaged 22,548.875 body bytes and 366 header bytes; every eligible revalidation request was a full `200` response (no cached `304` path because the response is `private, no-store`).

### 200 vs 304 and headers

| Probe | Result |
| --- | --- |
| Phase 1 `warm` 200 count / body bytes | 512 / 11,545,024 B |
| Phase 1 eligible `revalidate` 304 count / body bytes | 0 / 0 B (all 512 returned 200 with full body) |
| Phase 1 `Cache-Control` on 200 | `private, no-store` |
| Phase 1 `ETag` on 200 | Weak auto-generated ETag, e.g. `W/"5712-bMQfXoWgXUaIlMxaScg9Uw3Vc5o"` |
| Phase 1 `Vary` on 200 | `Origin` |
| Unversioned probe with `If-None-Match` echoing the auto ETag | `304`, 0 body bytes, 327 header bytes |

The last row is a server-side Express `send()` behavior: even with `Cache-Control: private, no-store`, Express evaluates a manually supplied matching `If-None-Match` and returns `304`. A compliant client cache must not reuse a `no-store` response, so the workload's `revalidate` scenario does not send that unusable validator; it measures the 200 path instead. The optimized implementation must make unversioned `no-store` responses unconditional and use only non-`no-store` owner-scoped validators for 200/304 behavior.

### Correctness and isolation

| Check | Observed |
| --- | --- |
| `thumbnailVersion` / versioned path supported | No (0 of 64 files) |
| Response data mismatches / bad content type / bad status | 0 / 0 / 0 across all scenarios |
| Synthetic origin reads | 0 in all scenarios (loopback S3 stub configured) |
| Media job rows changed | No; all `completed` rows and output keys unchanged before/after |
| Unauthenticated request | `401` |
| Other-owner request | `404` |
| Cross-owner/versioned request | Not applicable in Phase 1 |
| Stale `v` request | Not applicable in Phase 1 |
| `warm` DB SELECTs per request | ~3.0 (auth session, file authorization, media job lookup) |
| `concurrentOwners` DB SELECTs per request | ~3.03 (includes measurement noise/connection setup; bounded near 3 per request) |

## Phase 2 results

Same 64 synthetic persisted WebPs, 4 owners, 512 requests per scenario. Working tree after integrating the owner-scoped job lookup and post-read source fence. No failures; no origin reads or job changes. The reported total bytes are HTTP response headers plus body, excluding requests and transport overhead.

| Scenario | Statuses | p50 ms | p95 ms | Body bytes | Total bytes | DB SELECTs |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Warm | 512 × 200 | 3.434 | 4.630 | 11,545,024 | 11,787,712 | 1,536 |
| Revalidate | 512 × 304 | 3.188 | 3.955 | 0 | 222,720 | 1,536 |
| Concurrent owners (16 in flight) | 512 × 200 | 31.205 | 44.269 | 11,545,024 | 11,787,712 | 1,551 |

Revalidation transferred **98.1% fewer response bytes** than Phase 1. Unconditional responses carry 108 extra header bytes per image. Revalidation still checks the actual stored bytes for corruption before sending 304; it saves bandwidth, not disk I/O. A first implementation with four database reads had a 75.035 ms concurrent p95. Joining the authorized file with the most recent job brought the common path back to three reads including session authorization and a post-read ownership/source check. The job hint is rejected on identity mismatch, falling back to the exact job key. The measured p95 is for a single shared-host run, not a production SLA.

Separate album-list check: 5,100 synthetic image rows evenly distributed across 50 albums (102 each), disposable MySQL 8.4 and a local authenticated Express client. After two warmups, 20 sequential GETs checked every cover and count. Ranking only IDs and computing counts in the same query reduced p50/p95 from 114.8/118.3 to 84.4/86.8 ms compared with the first Phase 2 implementation. This is a complete album listing, not a single thumbnail hit.

## Optimized Phase 2 command

Run after the optimized backend changes are integrated in the working tree:

```bash
cd /home/soy-wb/projects/9drive-deployment
bash 9drive/backend/benchmarks/thumbnail-delivery-benchmark.sh \
  --worktree \
  --label phase2-optimized \
  --json /tmp/thumbnail-phase2-optimized.json
```

If the optimized backend is committed, use an exact commit export instead (also no checkout/reset):

```bash
cd /home/soy-wb/projects/9drive-deployment
bash 9drive/backend/benchmarks/thumbnail-delivery-benchmark.sh \
  --ref <optimized-commit> \
  --label phase2-optimized \
  --json /tmp/thumbnail-phase2-optimized.json
```

Optional rollback-flag check (the backend flag disables versioned revalidation and returns `no-store` behavior):

```bash
cd /home/soy-wb/projects/9drive-deployment
THUMBNAIL_REVALIDATION=false bash 9drive/backend/benchmarks/thumbnail-delivery-benchmark.sh \
  --worktree --label phase2-revalidation-off \
  --json /tmp/thumbnail-phase2-revalidation-off.json
```

The script reads `thumbnailVersion` from `GET /files/:id`. When present it uses `/files/<encoded id>/thumbnail?v=<opaque>` and revalidates with the returned strong ETag; when absent (Phase 1) it uses the unversioned path. It reports the same p50/p95, 200/304 counts and bytes, origin reads, DB SELECTs, concurrent-owner results, header samples, stale-version status, unversioned `no-store` probe and cross-owner checks so the Phase 1 and Phase 2 results are directly comparable. Individual workload sizes can be overridden with `BENCH_OWNERS`, `BENCH_FILES_PER_OWNER`, `BENCH_WARM_ROUNDS`, `BENCH_REVALIDATE_ROUNDS`, `BENCH_CONCURRENT_ROUNDS` and `BENCH_CONCURRENT_PER_OWNER`.

## Limitations

- This isolates warm persisted server delivery on loopback. It does not measure cold generation, queue wait, worker decoding, browser cache hit rates, viewport-to-painted timing, decode counts, mobile memory pressure, reverse-proxy/CDN behavior or PWA service-worker behavior.
- All 64 fixture rows are images; delivery of a video thumbnail is the same WebP read path once a durable output exists. The workload is small (64 distinct outputs), below the historical 5,000-item cache-cap scenario, and uses one synthetic WebP format/size distribution.
- The origin-read counter covers requests reaching the loopback S3 stub. No production provider or cloud network is reachable from the `--internal` network.
- DB SELECT counts use MySQL `SHOW GLOBAL STATUS LIKE 'Com_select'` deltas around each scenario. They include auth/session lookup and any background Prisma activity, so they are useful for comparing relative query counts rather than exact query plans.
- Header bytes are reconstructed from Node's raw response headers and are approximate; body bytes are exact. Latency is a single run on a shared host without container CPU/memory limits, so absolute values are not production SLOs.
- The synthetic origin stub returns an error if touched; a zero read count is confirmed by all responses returning expected bytes and all media jobs remaining unchanged.
- Browser/client Phase 2 checks (in-memory remount reuse, logout clearing, mobile memory) are separate from this backend delivery benchmark.
