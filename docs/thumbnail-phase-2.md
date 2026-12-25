# Phase 2 — cache correctness and speed

## Implementation and verification

Implemented in the working tree and tested on disposable stacks. Not a production rollout. See [browser measurements](thumbnail-client-benchmark.md), [server measurements](thumbnail-server-benchmark.md) and [independent rollback switches](../ops/media/README.md#phase-2-thumbnail-delivery-switches).

- Owner, file, provider, source identity and profile determine the opaque `thumbnailVersion`. Metadata edits do not change it. Albums return the cover ID and version from an owner-scoped query. A stale version returns 409. This depends on provider changes being observed: Drive sync detects checksums, but an out-of-band overwrite of the same S3 key is still not observable.
- A private strong validator covers the version and actual WebP bytes. Verify the session, owner, active file, derivative integrity and current source before 304. Responses vary by Authorization. Pending, errors and unversioned URLs use no-store. No CDN, Redis binary store or service-worker runtime cache. Chromium E2E verified actual network 200 → 304 across a reload through nginx, with a decoded image after revalidation.
- The shared cache retains up to 160 entries or 32 MiB estimated RGBA plus Blob bytes, whichever fills first. In-flight requests coalesce. Live consumers pin their leases; transient handles are released separately. Only versioned file thumbnails can be resident. Session changes, trash, deletion, disconnect, replace and cross-tab invalidations clear affected state. Expired or mismatched credentials cannot reuse ready entries. Remote revocations become known on the next authorization check, not through a server push channel.
- Shared intersection observers promote visible tiles. Directional viewer prefetch runs at lower priority. The adaptive scheduler uses one to three slots and backs off on pressure, with bounded jitter, Retry-After handling and per-attempt timeout. Aggregate counters contain no URLs, identifiers or media. No third-party reporting.
- A 512 MiB free-space reserve and inode checks protect output writes. Storage outages postpone fenced publication for one minute without spending a render attempt. Repair has a one-minute per-identity cooldown plus a process-local token bucket (burst 20, refill 20/min). Background cleanup preserves restorable outputs. A healthy directory replacing an unmounted volume cannot be identified by `statfs` alone.
- Validation: 219 backend core + 204 AI and 183 frontend core + 56 AI tests passed, no skips. Core and AI builds and Docker smoke suites passed. Benchmarks separate client reuse from durable-hit delivery; no claim about real-provider generation time or total device memory.

## Original scope


- Reproduce and rank slow paths using baseline data. Fix invalidation on metadata-only changes; regenerate missing/corrupt outputs, clean obsolete versions and permanently deleted files. Preserve trash/restore. Keep cleanup scans off response path. Monitor disk usage and define low-space behavior.
- Share bounded, session-scoped client cache and in-flight requests across views; reference-count URLs, prioritize visible items and back off transient failures. Use owner-scoped versioned validators with authenticated private revalidation where appropriate. Do not put private media in public/CDN or generic service-worker caches. Clear on logout, account switch, access changes and deletion.
- Gate: warm persisted hits make zero original-provider reads and zero generation calls. Warm in-memory remounts within budget make no duplicate requests. Replacement never shows stale content; no cross-account leakage. Compare cold/warm p50/p95 against baseline, check memory after long scroll, and publish measured improvement before rollout.

## Historical baseline ([pre-worker results](thumbnail-baseline.md))

- `frontend/src/components/ui/private-thumbnail.tsx` queues three loads, observes within 200px and revokes the object URL on unmount. `backend/src/modules/files/file.routes.ts` returns `private, no-store`. Repeated mounts can re-fetch and decode a server hit. Verify with Gallery scroll-away/back, Gallery → preview strip → Files and refresh.
- `backend/src/modules/files/thumbnail-cache.ts` keys on `updatedAt`, not just content changes. Test rename, move and first capture-date enrichment. Hits touch mtime; expiry is seven days **idle**. Default caps: 5,000 entries / 512 MiB. A miss awaits persistence including sync and scheduled eviction, which can scan the directory. Measure before attributing latency.
- `thumbnail.ts` fetches provider bytes and decodes inline on misses. Four local slots, then 429. Inspect failures and retries under multiple clients. Existing atomic publish and in-process request coalescing are worth preserving.
- Record cold generation, warm server and warm client separately before changes and after each phase. Same image/video fixtures, device, viewport, network and dataset including >5,000 items. Track p50/p95 viewport-to-painted thumbnails, queue wait, API latency/bytes, provider reads, disk hit/miss, decode count, duplicate requests and error rates. No file contents or credentials in telemetry.

## Dependency and experiments

Begin only after Phase 1's durable output identity and authenticated delivery contract are stable. Compare pre-worker, post-worker and optimized builds independently. Separate first generation from warm delivery. Use identical fixtures, fixed throttle and cold/warm browser profiles, record sample counts, median and tail; include concurrent owners and mobile memory pressure. Do not log tokens, signed URLs or media bytes.

## Work packages

1. Trace mount → queue → request → auth/DB → file read → decode → paint. Count visible tiles and repeat mounts, coalesced requests, cache outcomes by layer, status codes, 304s, transferred bytes and time to ready. Trace rapid direction changes and back navigation. Profile storage scans and saturation before adding infrastructure.
2. Correctness matrix: rename, move, star, EXIF indexing and AI results must not change content version. Replace bytes (including same-size replacement), profile change and provider resync must invalidate. Restrict trashed access, reuse after restore, purge after permanent deletion. Simulate truncated output, missing volume, disk full and orphan writes. Repair once per identity with rate limits; maintenance and quota accounting must not block reads.
3. Delivery: authorize before any conditional response. Use strong content/version validators and private authenticated revalidation; never shared CDN or generic service-worker caching. Test 200→304, replacement→200, access loss→403/404, logout/login, browser reload and expired sessions. Avoid negative caching of pending jobs. Verify actual response headers through reverse proxy and PWA.
4. Client: bounded byte-aware LRU keyed by session/owner, file, content revision and profile. Share in-flight work and decoded handles across Gallery, Files, albums and filmstrip. Release only after last consumer; abort unused work; prevent late writes after logout or replacement. Clear on account changes, removal and authorization loss. Check object URL leaks with repeated navigation and memory snapshots.
5. Scheduling: visible first, directional prefetch only with spare capacity, adaptive limits, bounded jittered retries honoring Retry-After. Stop on permanent errors. Avoid skeleton flashes on warm hits and scroll jumps on failures. Tune with measured device/network budgets, not fixed higher concurrency.
6. Roll out independently switchable client and HTTP behavior. On stale displays or privacy failures disable reuse immediately, bump cache namespace, clear session state and restore no-store. Retain durable server outputs. Compare memory, p95 and wrong-image/error rates before expansion.

## Provisional performance budgets (validate, not measured)

- Memory lookup <10ms, warm server p95 <50ms excluding network, repeated browsing hit rate >95% for a working set within budget. Report cold first paint separately.
- Zero duplicate concurrent fetches per identity, zero network for resident authorized remounts, zero cloud reads for valid durable hits, zero invalidations for metadata-only edits, zero cross-account or stale replacement displays.
- Publish before/after results with fixture size, concurrency, hardware, cache budget, test procedure and regressions. Do not relax confidentiality for speed.
