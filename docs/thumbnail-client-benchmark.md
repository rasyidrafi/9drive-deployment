# Thumbnail client browser benchmark

Script: [`9drive/e2e/thumbnail-bench.mjs`](../9drive/e2e/thumbnail-bench.mjs).

It runs Playwright/Chromium against an **actual production `frontend/dist` build** and mocks every `/api/**` request in the browser. It needs no backend, database, object storage, provider credentials, Docker services or network egress. The static server binds only `127.0.0.1` on an ephemeral port; all non-local requests (for example the synthetic Gravatar/DiceBear avatar request) are aborted and reported as `blockedExternalRequests`.

## Isolation and build procedure

Phase 1 baseline was measured from commit `60f614a9a7b5560af40e33b4f68d3929cd76ddc8` exported to a temporary directory with read-only git commands (no `checkout`, `reset` or worktree mutation):

```bash
base=/tmp/9p2-bench-phase1
rm -rf "$base" && mkdir -p "$base"
git -C 9drive archive 60f614a9a7b5560af40e33b4f68d3929cd76ddc8 | tar -x -C "$base"
# The archived tree has no node_modules. Dependencies are identical to the shared checkout.
cp -a 9drive/frontend/node_modules "$base/frontend/node_modules"
(cd "$base/frontend" && npm run build)
```

The archived build embeds the default `/api` base (no production URL or credentials). The script was invoked with:

```bash
cd 9drive
node e2e/thumbnail-bench.mjs \
  --app /tmp/9p2-bench-phase1 \
  --playwright /home/soy-wb/projects/rawroute-deployment/rawroute/node_modules/playwright-core \
  --out /tmp/phase1-bench.json
```

`--playwright` and `--chrome` are optional when `playwright-core`/`playwright` and Chromium/Chrome are already resolvable (`/usr/bin/chromium`, `/usr/bin/google-chrome`). `--help` lists all options (`--items`, `--remounts`, `--load-more-pages`, `--thumb-latency-ms`, `--skip-mobile`, `--json`).

### Run the optimized build

Run the same script with the optimized `frontend/dist`:

```bash
cd /home/soy-wb/projects/9drive-deployment/9drive
(cd frontend && npm run build)
node e2e/thumbnail-bench.mjs \
  --playwright /home/soy-wb/projects/rawroute-deployment/rawroute/node_modules/playwright-core \
  --chrome /usr/bin/google-chrome \
  --out /tmp/thumbnail-bench-optimized.json
```

For a reuse-disabled comparison, build with `VITE_THUMBNAIL_REUSE=false` and rerun the same command with a different `--out`. The script does not assume a specific cache implementation; it measures the built app's observable behaviour.

## Synthetic fixture and fixed timing

- **Dataset:** 5,100 synthetic gallery media rows (80% `image/jpeg`, 20% `video/mp4`), descending hourly `galleryAt`/`createdAt`, deterministic IDs (`bench-media-00000`…), and `thumbnailVersion: "bench-v1"`. Two non-media rows (`application/pdf`, `text/plain`) are included in `/api/files`; their IDs must never receive thumbnail requests. `/api/files` returns all 5,102 rows, so the desktop Files grid mounts the full dataset (documented separately because that render dominates its wall time).
- **Mock API:** `/api/gallery` is cursor-paginated at 60 rows per page (`nextCursor` is a deterministic offset); `/api/files` returns the full list; `/api/library/albums` is empty; `/api/library/stars` is empty; preview-token returns a mock preview path. Every response has `Cache-Control: private, no-store`, including thumbnails, so repeated network counts cannot be satisfied by the browser HTTP cache. All thumbnail and preview responses return the same valid 64×64 WebP (228 bytes).
- **Auth:** localStorage is seeded before React boots with a JWT-shaped access token whose payload has `sub: "bench-owner"` and `exp: 4102444800` (2100-01-01, far future; dummy signature), a non-empty refresh token, and the matching stored user (`9drive.accessToken`, `9drive.refreshToken`, `9drive.user`). No real tokens or credentials are used.
- **Fixed throttle:** 25 ms per thumbnail response (default, `--thumb-latency-ms`) and 8 ms per `/api/gallery` response. Quiet settle time is 100 ms after each step. Headless Chromium runs with service workers blocked and `prefers-reduced-motion`; notifications/animations do not affect readiness.

## Scenarios

Both devices start from a fresh browser context:

1. **Gallery initial:** open `/gallery` at top with 5,100-row dataset.
2. **Repeated SPA remounts:** Gallery → Trash → Gallery, repeated `--remounts` times (default 4) without a page reload. Trash is a lightweight route and records URL-memory after leaving Gallery.
3. **Scroll away/back:** scroll down 1,200 px (enough to unmount top virtual rows without triggering the next-page sentinel) then scroll back to top.
4. **Preview strip:** open the first Gallery preview, wait for the full preview stage and visible filmstrip thumbnails, then close it.
5. **Pagination:** click **Show more** three times (default 3), wait for each appended page, scroll into the new rows, and wait for visible thumbnails. Using the explicit button avoids the fast-mock sentinel feedback loop that can otherwise load many pages in one step.
6. **My drive cross-view (desktop only):** open `/all-files`; the 5,102-row mock mounts the full `FileGrid`, whose visible tiles share file IDs with the Gallery pages already loaded. Mobile uses a 390×844 viewport, DPR 2, touch and mobile layout; it skips the Files grid to stay focused on Gallery/scroll/preview/pagination memory pressure.

## Measurement definitions

- **Tile ready (ms):** per `.private-thumbnail` element, time from insertion in the DOM to `data-ready="true"` (or decoded image `complete`/`naturalWidth > 0` fallback). This includes client queue wait, mocked network latency, object URL creation and image decode; it excludes page boot and feed API time.
- **Visible ready (ms):** per step, time from the step's action (or document init script for initial load) until all visible, not-clipped `.private-thumbnail` elements in the step's scope are ready. This includes React/feed work for route and scroll steps.
- **Percentiles:** nearest-rank (index `ceil(n*q)-1`) over collected samples; both `p50` and `p95` are reported with sample count `n`. Step-level raw samples are not emitted in JSON.
- **Network counts:** every `/api/files/:id/thumbnail` request is counted at initiation with `initiated`, `fulfilled`, `aborted`, `bytes`, `uniqueFileIds`, `repeatRequests`, `newRequests`, `withinStepDuplicates`, `versionedRequests` (has `?v=`), and `nonMediaRequests`. `repeatRequests` means the same file ID was requested in an earlier step of the same browser session (initial step uses an empty prior set); `newRequests` is initiated count minus repeat count. All API requests are mocked and counted by category; `galleryPages` counts non-album `/api/gallery` GET responses.
- **URL memory:** init-script wrappers around `URL.createObjectURL`/`URL.revokeObjectURL` maintain a live `Map` of URL → Blob byte size. Reported totals: cumulative `created`/`revoked`, active count/bytes at end, peak count/bytes, active count after each Gallery→Trash leave, `maxActiveAfterLeave`, and `leakGrowthAcrossLeaves` (last leave minus first leave; positive means retained URLs grow per remount).
- **Cache eligibility:** `thumbnailPathsVersioned` (`true`/`false`/`mixed`), count of versioned/unversioned requests, non-media thumbnail requests (must be 0), and repeat-request counts for remounts, scroll-away/back, preview strip and cross-view Files. Combined with `Cache-Control: no-store`, zero repeat requests demonstrate in-memory client reuse; non-zero repeat requests demonstrate missing eligibility/reuse.
- **Failures:** any page error, unmocked API endpoint, readiness timeout, or thumbnail request for a non-media file. Blocked external requests are reported, not failures (isolation still holds).

## Phase 1 baseline results (commit `60f614a`)

Environment: Linux x64, 8 CPUs, 58.9 GB RAM, Node `v26.15.1`, Google Chrome `159.0.8154.58` headless; built dist 26 files, 581,659 JS bytes, 105,911 CSS bytes. Run at 2026-12-25 (UTC generation timestamp in `/tmp/phase1-bench.json`). All runs use the same fixture, 25 ms thumbnail latency, 8 ms gallery API latency, 4 remounts, 3 pagination pages. No failures; 0 external responses allowed through.

Overall (excluding the desktop Files grid mount, shown separately):

| Device | Tile ready p50 / p95 (n) | Visible ready p50 / p95 (n) |
| --- | --- | --- |
| Desktop 1280×800 DPR 1 | 140.5 / 283.9 ms (227) | 273 / 673 ms (11 steps) |
| Mobile 390×844 DPR 2 | 99.2 / 169.8 ms (130) | 179.7 / 565 ms (11 steps) |

Desktop steps:

| Step | Thumbnail requests | Repeat | Visible ready | Tile ready p50 / p95 (n) |
| --- | ---: | ---: | ---: | --- |
| Gallery initial | 20 | 0 | 673 ms | 137.4 / 226.2 ms (20) |
| Remounts ×4 | 80 | 80 | p50 256 / p95 273 ms | 132.4 / 229.8 ms (80) |
| Scroll away | 24 | 0 (new) | 276 ms | 161.9 / 258.3 ms (20) |
| Scroll back | 8 | 8 | 111.4 ms | 72.5 / 105.3 ms (8) |
| Preview strip | 15 | 15 | 192.7 ms | 99.3 / 162.6 ms (15) |
| Pagination ×3 | 84 | 0 (new) | p50 394.2 / p95 394.8 ms | 184.1 / 315.7 ms (84) |
| My drive Files grid | 24 | 24 | 6656.7 ms | 3696.3 / 5440.9 ms (24) |

Mobile steps:

| Step | Thumbnail requests | Repeat | Visible ready | Tile ready p50 / p95 (n) |
| --- | ---: | ---: | ---: | --- |
| Gallery initial | 12 | 0 | 565 ms | 71.4 / 134.3 ms (12) |
| Remounts ×4 | 48 | 48 | p50 170.6 / p95 184.2 ms | 79.5 / 141.4 ms (48) |
| Scroll away | 12 | 0 (new) | 143.8 ms | 75.4 / 130.8 ms (12) |
| Scroll back | 4 | 4 | 78.4 ms | 44.3 / 73 ms (4) |
| Preview strip | 6 | 6 | 101.1 ms | 35.5 / 65.9 ms (6) |
| Pagination ×3 | 48 | 0 (new) | p50 245.4 / p95 273.7 ms | 109.9 / 195.8 ms (48) |

Network, URL memory and cache eligibility:

| Metric | Desktop | Mobile |
| --- | ---: | ---: |
| Thumbnail requests initiated / fulfilled / aborted | 255 / 255 / 0 | 130 / 130 / 0 |
| Repeat thumbnail requests (rate) | 127 (49.8%) | 58 (44.6%) |
| Distinct fetched file IDs | 128 | 72 |
| Versioned requests / unversioned | 0 / 255 | 0 / 130 |
| Non-media thumbnail requests | 0 | 0 |
| URL objects created / revoked | 255 / 231 | 130 / 112 |
| Active URLs / bytes at end | 24 / 5,472 B | 18 / 4,104 B |
| Peak URL count / bytes | 39 / 8,892 B | 20 / 4,560 B |
| Active URLs after each Gallery leave | [0, 0, 0, 0] | [0, 0, 0, 0] |
| Leak growth across remounts | 0 | 0 |
| Blocked external origins | gravatar.com, api.dicebear.com | gravatar.com, api.dicebear.com |

Interpretation of the Phase 1 baseline:

- Every SPA remount re-fetches all 20 desktop / 12 mobile visible tiles (`zeroNetworkSteps: 0`), because `PrivateThumbnail` revokes its object URL on unmount and always uses `cache: no-store`/fresh fetch.
- Scroll-away/back re-fetches the remounted top rows (8 desktop, 4 mobile) and the preview filmstrip re-fetches all visible strip thumbnails (15 desktop, 6 mobile), even though those file IDs were already loaded in the same session.
- Cross-view My drive repeats all 24 visible top files on desktop; the 5,102-row `FileGrid` mount itself costs ~6.4 s and dominates `files_open` visible ready, so its tile/mount wall time should be read separately from thumbnail-specific latency.
- No leaked object URLs after Gallery leaves or across remounts; active URLs remain bounded by the current viewport/Files grid and are revoked on unmount. Non-media documents never request thumbnails. All thumbnail paths are unversioned in Phase 1 (`thumbnailPathsVersioned: false`).
- Optimization acceptance signal for Phase 2: the same run on the optimized build should show `thumbnailPathsVersioned: true` (or consistent versioned requests), `remount.totalRequests: 0`, `scrollBack.repeatRequests: 0`, `previewStrip.repeatRequests: 0` (for already-loaded IDs), `filesView.repeatRequests: 0` for resident Gallery IDs, unchanged `nonMediaThumbnailRequests: 0`, no URL growth across remounts (`leakGrowthAcrossLeaves <= 0`), and lower warm `visibleReadyMs`/`tileReadyMs` for remount/scroll/preview without relaxing `private, no-store` mock responses.

## Phase 2 results

Same default script, browser, 5,100 items, three additional Gallery pages and 25 ms mock response delay. All requests used versioned paths. No non-media requests or benchmark failures. The small fixture measures a working set that fits; the object URL instrumentation counts compressed Blob bytes, **not** browser heap or GPU-decoded memory.

| Metric | Desktop | Mobile viewport |
| --- | ---: | ---: |
| Initial visible ready | 590.5 ms | 540.6 ms |
| Initial tile p50 / p95 | 108.6 / 198.4 ms | 74.7 / 100.8 ms |
| Remount visible ready p50 / p95 (4 each) | 35.2 / 39.1 ms | 28.5 / 34.4 ms |
| Remount tile p50 / p95 | 0 / 0 ms (64) | 0 / 0 ms (32) |
| Remount requests, Phase 1 → Phase 2 | 80 → 0 | 48 → 0 |
| Scroll-back requests, Phase 1 → Phase 2 | 8 → 0 | 4 → 0 |
| Preview strip requests, Phase 1 → Phase 2 | 15 → 0 | 6 → 0 |
| Files requests, Phase 1 → Phase 2 | 24 → 0 | not run |
| Total thumbnail requests | 130 | 80 |
| Repeat requests | 0 | 0 |
| Final live URLs / compressed bytes | 128 / 29,184 | 72 / 16,416 |

Zero tile times mean “already ready when observed”, not zero browser painting time. Remount p95 includes loading the Gallery metadata. The initial tile counts differ: the new Gallery waits for actual canvas dimensions before mounting the grid. Previously, a transient 1px row estimate started work that was then cancelled. Files still mounts the full list: even with zero thumbnail requests it took 2,288.7 ms to show the large desktop grid. See the follow-up below for the virtualized implementation.

With `--load-more-pages 9` the working set exceeded 160 entries. Desktop and mobile peaked at 163 and 162 live URLs respectively, including transient and pending consumers outside the resident LRU. Returning to Files after eviction required 29 desktop fetches. Actual in-document logout released **326/326 desktop and 168/168 mobile URLs**, leaving zero live bytes. This stress run still had zero requests on all eight initial remounts. Physical memory pressure on a real phone was not simulated.

## Coverage and limitations

Measured: real built React app DOM/interaction, 5,100-item mocked dataset, repeated SPA remounts, scroll unmount/remount, preview filmstrip, deterministic pagination, desktop cross-view Files grid, mobile viewport/DPR/touch layout, thumbnail network counts/bytes/versioned eligibility, DOM tile-ready and visible-ready percentiles, URL object lifetime/leaks, and non-media exclusion.

Not covered by this browser benchmark: real backend auth/DB/provider/storage latency, HTTP conditional `200→304` revalidation (responses are deliberately mocked no-store), server-side queue generation or worker completion, cross-account switching, album cover hooks (albums mock is empty), face thumbnails/People UI and AI overlays, browser reload with HTTP cache enabled, true slow-network throttling beyond the fixed per-response delay, and production hardware/network performance. These remain unit/integration/e2e or staging checks; no production resources were used for these measurements.


## Follow-up: My Drive grid and list virtualization

Run the optimized command above with `--check-files`. Use the default 5,100 media items plus two documents. The script checks the mounted range, layout, final partial row, focus across a scroll jump, selection after unmount/remount, and a desktop resize from 1280 to 690 pixels and back. The extra checks run after Files readiness and before logout; their requests are not part of `files_open`.

For more than 80 files the UI measures a real row and the CSS column count, keeps a viewport plus overscan, and pins focused controls, their Tab neighbours and the drag source. The full array remains available for sorting, selecting all and preview navigation. This does not paginate the API or virtualize folders. Browser find-in-page can only match mounted content; use app search for the full library.

| Mode | Items mounted at start / end (of 5,102) |
| --- | ---: |
| Desktop grid | 42 / 46 |
| Desktop list | 15 / 20 |
| Mobile grid | 21 / 28 |
| Mobile list | 16 / 22 |

In the same synthetic SPA scenario, desktop Files visible readiness changed from 2,288.7 ms (Phase 2 before virtualization) to 488.9 ms, with zero additional thumbnail requests in both cases. The mobile viewport measured 472.3 ms after virtualization. These are single-step readings, not percentiles or production latency. A stress test found that fractional row measurements could accumulate roughly 80px of drift by the final list row; the virtual stride uses integer layout height so it stays independent of the sampled row's scroll position.
