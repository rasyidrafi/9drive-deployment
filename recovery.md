# Implementation plan: automatic, format-agnostic media recovery

## 1. Product contract

Treat recovery as a **core media presentation service**, separate from storage compression.

Every successfully uploaded file up to **10 GiB inclusive (10,737,418,240 bytes)** enters inexpensive byte-based identification automatically, irrespective of its filename, declared MIME type, provider or compression settings.

For identified visual media, the service attempts to produce the best independently verified private presentation available:

| Outcome | Meaning | User experience |
|---|---|---|
| `NORMAL` | Complete presentation verified without reconstructing damaged structures | Image displays or video plays normally |
| `REPAIRED` | Complete presentation verified after deterministic reconstruction | Automatically display recovered derivative |
| `PARTIAL` | Only specified pixels, frames, time intervals or tracks can be verified | Automatically display a clearly identified incomplete preview |
| `UNAVAILABLE` | No defensible presentation can be constructed | Original remains downloadable; concise reason |
| `NOT_MEDIA` | No supported visual media identified | Existing non-media behavior |

A normal presentation can still require transcoding for browser compatibility. A repair need not reduce file size.

**Non-negotiable invariants:**

- No repair button, confirmation dialog or approval step.
- Never modify, replace, delete or retire an original as a consequence of recovery.
- No mandatory compression savings.
- Never describe a partial reconstruction as complete.
- No synthesized missing content, invented audio, guessed frame rates or blanket decoder error suppression.
- Do not expose intentionally trimmed, hidden, disabled or otherwise excluded content.
- No automatic audio-only, document, SVG, archive or executable processing through this pipeline.
- Existing trusted compression validators remain strict.
- Unsupported formats and genuinely missing information are legitimate terminal outcomes. Universal identification and best effort do not imply universal restoration.

## 2. Existing implementation constraints

The current code has useful building blocks, but no single existing pipeline satisfies this contract.

| Existing area | Relevant limitation |
|---|---|
| `uploads/upload-media.ts` | Only infers selected BMFF image types when declared MIME is generic. |
| `media/profile.ts`, `media/queue.ts` | Thumbnail eligibility uses a narrow MIME allowlist. |
| `compression/policy.ts` | Images limited to 64 MiB, videos to 10 GiB; output must save at least 5%. |
| `compression/raster-source.ts` | Collects image bytes in memory for common raster formats. |
| `compressor/normalize-video.ts` | Constrains output by original size; selects one audio stream. |
| `compression/publication.ts` | Replacement retires the original. Inappropriate for recovery. |
| `renditions/queue.ts` | MIME-based eligibility; 64 MiB image and 10 GiB video limits. |
| `renditions/image-source.ts` | Excludes animations and may return the original rather than generating an artifact. |
| `renditions/worker-settings.ts` | Default image job budget is 512 MiB, insufficient for staging large images. |
| `processing-worker/engines.ts` | Advertises only 64 MiB for image renditions. |
| `media-frames/` | Useful bounded animation compositors and timeline parsers, but preview sampling is not proof of completeness. |
| Upload configuration | Application and deployment currently default to 5 GiB, including both nginx request ceilings. |

**Do not solve this by globally replacing 64 MiB constants with 10 GiB.** That would turn existing bounded in-memory paths into memory hazards.

---

## 3. End-to-end architecture

```text
Upload / resumable completion / eligible provider import
                    │
          Durable source registration
                    │
      Verified immutable source generation
                    │
         Bounded byte identification
                    │
       Presentation and safety analysis
                    │
      ┌─────────────┼──────────────┐
      Still       Animation       Video + audio
      └─────────────┼──────────────┘
                    │
       Normal → alternative decoder
          → deterministic repair
          → verified partial
                    │
       Independent trusted verification
                    │
       Atomic private artifact publication
                    │
     Viewer / thumbnails / gallery / playback
```

Introduce a feature-local module:

```text
9drive/backend/src/modules/recovery/
  policy.ts
  types.ts
  registry.ts
  identify.ts
  source.ts
  queue.ts
  scheduler.ts
  planner.ts
  coverage.ts
  progress.ts
  publication.ts
  delivery.ts
  backfill.ts
  adapters/
    raster.ts
    jpeg.ts
    png.ts
    webp.ts
    gif.ts
    heif.ts
    tiff.ts
    bmff.ts
    matroska.ts
    riff.ts
    transport.ts
    elementary.ts
  render/
    still.ts
    animation.ts
    video.ts
    audio.ts
  verify/
    still.ts
    animation.ts
    video.ts
    audio.ts
    artifact.ts
```

Reuse existing source fencing, decoder process management, rendition storage, worker admission and comparison primitives. Extract reusable pure helpers where necessary rather than duplicating the complete compression or rendition system.

The new component owns recovery decisions, evidence, coverage and publication eligibility. Existing rendition infrastructure remains responsible for serving compatible media.

## 4. Durable data model

Add a backward-compatible Prisma migration and regenerate the client.

### `MediaRecoveryJob`

Suggested fields:

- `id`, `userId`, `fileId`
- `sourceVersion`, `sourceSha256`, `sourceBytes`
- `sourceGeneration` — normalized provider generation proof, not credentials
- `policyVersion`, `classificationVersion`
- `detectedKind`: `still | animation | video | non_media | unknown`
- `detectedFormat`, `detectedMimeType`
- `status`, `stage`, `outcome`, `reasonCode`
- `adapterId`, `adapterVersion`, `planDigest`
- `attempt`, `availableAt`, `priority`
- `workerId`, lease hashes/expiry, validation lease hashes/expiry
- `progressBytes`, `progressTotalBytes`, `progressUnits`, `progressTotalUnits`
- bounded `evidenceSummary` and `coverageSummary`
- `createdAt`, `updatedAt`, `completedAt`

Unique identity:

```text
(userId, fileId, sourceVersion, policyVersion)
```

Index claimable status/availability, owner/status, and source lookup. Use decimal strings for bigint API fields.

### `MediaRecoveryArtifact`

- Owner, file, source version and recovery job identity.
- Immutable artifact version and private storage key.
- Manifest digest, individual artifact digests and sizes.
- Presentation kind, outcome, output MIME.
- Dimensions, duration, frame count, track summaries.
- Verified coverage descriptor.
- Access scope and publication state.
- Publication/retention timestamps.

Use bounded manifests or separate hashed sidecars for large frame/segment inventories, not multi-million-entry JSON database columns.

Maintain a stable current-publication pointer for each owner/file/source. A failed reprocessing attempt must never replace a good derivative.

### State machine

```text
WAITING_SOURCE → QUEUED → IDENTIFYING → ANALYZING
  → RENDERING → VALIDATING → PUBLISHING → READY

Alternative states:
  DEFERRED_CAPACITY
  RETRY_WAIT
  UNAVAILABLE
  NOT_MEDIA
  SUPERSEDED
  CANCELLED
```

Keep processing state separate from quality outcome. A successful partial recovery is `READY + PARTIAL`, not a failure waiting for infinite retries.

Do not change the original `File.mimeType`, checksum, provider identity, original digest or original size to record detection. `media/version.ts` includes MIME in source identity; rewriting it during recovery would create unnecessary invalidations and possible loops.

Expose effective presentation metadata separately.

---

## 5. Upload and source integration

### 5.1 Support 10 GiB through the actual upload stack

Update defaults consistently:

- `9drive/backend/src/config/env.ts`
- `9drive/docker-compose.yml`
- deployment `docker-compose.yml`
- `9drive/frontend/nginx.conf`
- deployment `nginx/9drive.conf.example`
- deployment upload documentation and example configurations.

Set:

```text
MAX_UPLOAD_BYTES = 10737418240
client_max_body_size = 10241m
```

The extra MiB accommodates multipart framing, matching `backend/src/server.ts`.

Preserve chunking, streaming, quota reservations, duplicate admission, acknowledged offsets and provider-specific multipart behavior. The request limit applies to the entire form; use resumable uploads for large combined batches.

Audit intermediate proxies, configurable limits, browser upload paths and worker ingress independently. Explicitly test exact-boundary behavior rather than relying on configuration inspection.

### 5.2 Register jobs transactionally

Add `enqueueRecoveryInTransaction(tx, file)` beside existing upload publication logic in:

- `uploads/upload-route-form-provider.ts`
- `uploads/google-session.ts`
- `uploads/s3-session.ts`
- `uploads/s3-multipart-completion.ts`

Use the same helper for eligible imported or newly changed sources in `google/google-sync.ts`.

Do not rely on an after-response callback.

For form uploads with a verified digest, immediately queue identification. For resumable uploads, create `WAITING_SOURCE` alongside the pending digest; transition it transactionally after `uploads/content-verification.ts` establishes the stored content digest.

Reuse the verified upload stream for bounded sniffing where practical. Never make complete decoding a condition of upload success.

### 5.3 Source integrity

Build `recovery/source.ts` on the patterns in:

- `uploads/content-verification-source.ts`
- `renditions/source.ts`
- `renditions/source-provider.ts`
- `compression/validate-io.ts`

Requirements:

1. Check active owner, file, account, provider and source version before reads.
2. Pin provider identity, size and usable generation validator.
3. Use conditional/range reads where supported.
4. Enforce exact ranges, identity encoding, declared length and total bytes.
5. Hash the full immutable staged source or complete streamed passes.
6. Reinspect the provider generation before publication.
7. Abort on source changes, lease loss, deletion, account disconnection or owner suspension.

Use the committed content digest as additional evidence. If no strong source-generation proof is available, require a full digest-matching read before publishing.

A short provider response is a **transfer failure**, not evidence of damaged media. Only a verified, fully received source may be classified as intrinsically truncated.

---

## 6. Byte-based identification and safe extensibility

### Identification algorithm

1. Read a bounded prefix, initially 64 KiB.
2. Read selected additional ranges or a bounded tail only when the candidate parser needs them.
3. Inspect structural signatures, not filename extensions.
4. Resolve competing candidates using bounded structural parsing and allowlisted probe results.
5. Determine whether the object contains an intended visual presentation.
6. Persist classification, confidence and evidence version.

Examples:

- RIFF form type distinguishes WebP, AVI and WAV.
- ISO BMFF requires brand, item and track inspection to distinguish AVIF/HEIF, image sequences, MP4/MOV and audio-only files.
- EBML requires document and track analysis to distinguish WebM/Matroska video from audio-only media.
- TIFF and BigTIFF require validated image directories and image data references.
- PNG requires `acTL` and frame structure inspection to distinguish APNG.
- Ogg and MPEG transport streams require actual visual stream identification.
- Attached cover artwork alone does not make audio a video.
- Raw elementary streams require a sufficiently strong sequence of valid codec structures, not a coincidental start code.

Declared MIME may inform diagnostics but cannot authorize decoding or override contradictory bytes.

### Adapter contract

Each adapter should provide:

```ts
interface RecoveryAdapter {
  id: string
  version: number
  capabilities: AdapterCapabilities
  identify(input: BoundedReader): Promise<Identification>
  analyze(input: VerifiedSource): Promise<PresentationEvidence>
  plans(evidence: PresentationEvidence): RecoveryPlan[]
  verify(input: VerificationInput): Promise<VerifiedCoverage>
}
```

Each registered capability declares:

- Accepted structural signatures.
- Demuxers and decoders.
- Supported stream and image features.
- Input and decoded-work limits.
- Supported normal, repair and partial operations.
- Required verification methods.
- Compatible output profiles.
- Capability self-tests and fixture references.

The registry is static, versioned and code-reviewed. No dynamically selected executable, shell command, arbitrary plugin, remote URL or worker-provided decoder argument.

Only advertise a capability after confirming it works with the shipped decoder build.

### Safety boundary

Run both probing and decoding in constrained subprocesses with:

- Explicit format and codec allowlists.
- No network.
- No unrestricted filesystem access.
- Read-only source descriptor or isolated private input directory.
- No playlists, concat, external data references, device inputs or arbitrary protocols.
- Bounded stdout, stderr, probe depth, stream count and allocations.
- CPU, memory, process, timeout and scratch limits.
- Termination and complete process reaping on cancellation.

Do not send arbitrary unidentified data into Sharp, FFmpeg or other generic loaders. Reject active-content, unsupported document and ambiguous polyglot candidates before rendering.

---

## 7. Recovery cascade

Use an ordered, finite plan per source. Record which plan succeeded and why earlier plans failed.

### A. Still images

1. **Strict normal decode** using the appropriate explicitly selected loader.
2. **Alternate strict decoder** for supported formats or features the primary library cannot decode.
3. **Deterministic structural reconstruction**, only where evidence is complete.
4. **Bounded partial image**, only for provably valid regions or independently encoded representations.
5. Otherwise `UNAVAILABLE`.

Examples of permitted reconstruction:

- Repair a missing terminal marker where full image data and expected dimensions can independently be established.
- Correct an outer RIFF size when every internal chunk, pad byte and extent is validated.
- Reconstruct a PNG terminal structure only when critical data, decompression completeness and checksums support it.
- Remove malformed nonessential metadata if the visual interpretation is independently known.
- Decode valid TIFF strips/tiles or HEIF primary-item data when their references and extents are trustworthy.

Do not indiscriminately rebuild corrupted critical headers, use a JPEG thumbnail as proof of complete full-resolution recovery, or accept decoder-filled gray regions as recovered pixels.

For partial output, preserve known geometry, identify missing regions in the coverage descriptor, and visibly distinguish missing areas from original image content. If a safe full-canvas presentation is impossible, publish a clearly labelled verified crop or supported embedded preview only when it represents the intended image.

Apply orientation, crop, color conversion and alpha handling exactly once. Do not expose auxiliary depth images, hidden layers, masks or unrelated embedded images.

### B. Animated images

Support GIF, animated WebP, APNG and AVIF/HEIF sequences according to verified decoder capability.

1. Parse frame boundaries, timing, canvas, blend method, disposal method, orientation, loop behavior and inter-frame dependencies.
2. Decode/composite frames sequentially using bounded canvases.
3. Try alternate compatible decoding if strict parsing fails.
4. Reconstruct missing terminal containers only when frame completeness is established.
5. If damage interrupts the sequence, retain the longest provably complete presentation interval.
6. Resume after a damaged interval only at an independently reconstructable canvas/reset point.

Reuse the composition logic from `media-frames/animation.ts`, `animation-gif.ts`, `animation-webp.ts`, `sequence-apng.ts` and `sequence-avif.ts`.

Do not reuse preview sampling as a completeness test. Validate every emitted frame and its timing.

Prefer an animated WebP artifact where feasible. For sequences exceeding that profile, use an explicitly identified video presentation when semantics can be preserved, including loop behavior and necessary transparency support. A static frame from a damaged animation is `PARTIAL`, not a successfully recovered animation.

Never confuse multi-page TIFF, image collections or an icon’s alternate resolutions with animation.

### C. Video and associated audio

1. Strict structural analysis and demux.
2. Strict complete decode using an allowlisted compatible decoder.
3. Lossless remux when the tracks are browser-compatible and presentation semantics are preserved.
4. Transcode to a supported browser profile when necessary.
5. Apply format-specific deterministic repairs to a private source view.
6. Recover verified independently decodable intervals when complete reconstruction fails.
7. Fall back to a verified poster only when no safe playable interval is available.

Prefer fast-start H.264/AAC MP4 where compatible. Support verified WebM profiles or HLS when container, browser, size or delivery requirements justify them.

Do not confuse the current `movie-source.ts` first-video/first-audio selection with general track preservation. Build a complete track inventory, including:

- Enabled/default video and alternate visual programs.
- Associated eligible audio tracks and languages/dispositions.
- Codec parameters, timestamps, offsets, delay and padding.
- Rotation, display geometry and applicable edit semantics.
- Encryption and external-reference indicators.

Preserve associated intended audio tracks when supported. Verify each independently. Preserve language/default selection where possible; never silently replace an unavailable default with an unrelated commentary track.

If valid video survives but some associated audio cannot be recovered, publish `PARTIAL` with explicit missing-track coverage. Do not fabricate silence or claim equivalent audio. If only audio survives, do not publish an audio-only recovery as video.

### D. Partial video rules

Recover only from independently decodable boundaries:

- Valid access points, parameter sets and reference dependencies.
- Confirmed time intervals with source packet provenance.
- Audio intervals aligned to the same verified presentation window.
- Explicit discontinuities where content is missing.

Prefer separate verified segments or a manifest with original timeline coordinates. Do not concatenate separated intervals as if uninterrupted, stretch time to cover gaps, repeat the last good frame or conceal missing sections.

A video whose available first five seconds decode successfully is not necessarily a complete five-second video.

---

## 8. Format-specific repair adapters

The general architecture must not depend on MP4 internals.

| Family | Normal capability | Initial recovery operations |
|---|---|---|
| JPEG | Baseline/progressive strict decode | Terminal marker and verified scan completeness; independently valid partial regions where supported |
| PNG/APNG | Chunk, CRC and image/frame decode | Verified terminal structure; complete frame prefixes |
| GIF | Frame and disposal parsing | Verified complete frame prefixes, missing terminal trailer |
| WebP | RIFF/chunk and pixel validation | Outer length correction; complete animation intervals |
| AVIF/HEIF/HEIC | Primary item, grid and supported sequence decode | Validated primary-item reconstruction and bounded independent images |
| TIFF/BigTIFF | Directory/strip/tile decoding | Valid extents and independently proven tiles |
| BMP/ICO/JP2 | Strict alternate raster decoder | Selected validated image representation |
| MP4/MOV/M4V | Sample tables, fragments, edit timing | Bounded outer metadata repair, verified relocation, narrowly proven timing reconstruction |
| Matroska/WebM | EBML tracks, clusters, timestamps | Rebuild seek cues/index or duration from proven clusters |
| AVI | RIFF streams/chunks and timing | Rebuild index from validated chunk boundaries and stream headers |
| MPEG-TS/PS | Program and packet parsing | Continuity-aware independently decodable intervals |
| Ogg/FLV/ASF | Track and packet analysis | Verified remux or bounded intact intervals |
| Other registered raster/video formats | Explicit runtime capability required | Strict decode first; no unsupported generic repair guesses |

The broader allowlisted raster paths already present in `compression/raster-source.ts` include JPEG 2000, JPEG-LS, PNM, PCX, QOI and DDS. The broader movie demuxer list in `compression/movie-source.ts` also includes additional legacy and elementary formats. Inventory these explicitly and test them before advertising support.

Camera RAW, JPEG XL, unusual professional codecs, damaged elementary streams and other new families require dedicated decoder support and fixtures. Recognize them where possible and report `UNSUPPORTED_DECODER` or `UNSUPPORTED_FEATURE` until supported.

### The diagnosed AVC file: one BMFF adapter

The available evidence shows an exact 32-bit duration-wrap relationship:

```text
51,829,551,774 = 12 × 2³² + 289,944,222
51,940,774,107 − 111,222,333 = 51,829,551,774
```

Create a narrow `bmff-duration-wrap-v1` recovery plan requiring:

- Complete inner structures and the known malformed final outer `moov` pattern.
- Self-contained, fully partitioned media data.
- Exact sample, chunk and timing counts.
- Confirmation of the affected duration field’s width/version.
- Exact congruence of decoded duration and wrapped header duration.
- Consistent rounding of the short track/movie/edit durations.
- A single unit-rate composition-offset edit at the earliest presentation timestamp.
- No conflicting edits, alternate programs or evidence of an intentional shortened presentation.
- Independent complete decode and matching presentation timeline.

Compute DTS from `stts` using BigInt and PTS from signed/unsigned `ctts`. Sort presentation positions while retaining sample identity. Preserve original presentation timing rather than forcing CFR.

The observed small gaps/overlaps must be measured. Compare display-order spacing, adjacent residuals, endpoint and accumulated drift independently of decode-order duration. A conservative initial jitter proposal is 0.25 ms or 1% of nominal frame duration, whichever is smaller, for the narrow near-CFR repair profile. Genuine VFR is not an error and must follow separate presentation-timing validation.

If all checks pass, build a corrected private header with a version-1 media duration, consistent movie/track durations, the validated presentation offset and adjusted chunk offsets. Stream unchanged media bytes and verify all 932 frames and approximately 51.82955 seconds.

This evidence strongly supports an overflow defect but is not proof of editorial intent. If the edit remains genuinely ambiguous, do not automatically expose samples outside the defensible presentation window.

---

## 9. Publication verification

A worker returning success is not evidence of recovery. The trusted server must independently establish the source presentation, then verify the proposed output.

### Common requirements

- Reidentify the source from pinned bytes.
- Independently compute or validate the recovery plan.
- Verify source generation, candidate hash, byte count and output MIME.
- Reject unknown output structures, unauthorized files, extra tracks, unsupported metadata and external references.
- Enforce exact planned coverage and outcome.
- Run validation in a restricted trusted process, separately from the rendering worker.
- Never allow a worker to decide its own result is complete.

### Verification by media kind

| Kind | Required evidence |
|---|---|
| Still | Independently decoded reference, dimensions, orientation, alpha, color transformation and full pixel comparison at the target resolution |
| Animation | Every composited frame, ordering, duration, cumulative timing, loop count, alpha and canvas |
| Lossless remux | Ordered sample/packet payload digests, codec configuration, stream mapping, timestamps and complete decode |
| Transcoded video | Every decoded frame, presentation timing, geometry, allowed scaling and quality comparison |
| Audio | Per-track packet equivalence for copy, or decoded sample comparison, start/end offsets, channel mapping and synchronization for conversion |
| Partial | Exact verified subset, dependency closure and explicit missing coverage |

Reuse applicable primitives from `compression/validate-image-metadata.ts`, `validate-video.ts`, `validate-video-probe.ts`, `validate-audio.ts` and `validate-video-nals.ts`.

Current all-frame video SSIM checks provide a useful baseline: minimum frame score 0.90 and mean 0.96. Maintain existing thresholds where applicable; do not use a high average to excuse omitted frames or altered timing.

The normalized movie verifier’s 150 ms duration tolerance and packet-count comparison are insufficient as standalone recovery evidence. Add per-frame rational timestamp checks with output-clock quantization allowance.

For restricted edits, ensure the derivative’s actual bytes contain no unauthorized discarded footage. A stream-copy remux that merely hides excluded samples with another edit list is not sufficient when those samples could be extracted. Re-encode boundary GOPs or the authorized presentation as necessary.

Never weaken existing compression validation to accept partial outputs. Recovery partial verification is a separate contract.

---

## 10. Resource model for 10 GiB inputs

### Hard policy boundaries

| Resource | Policy |
|---|---|
| Source size | `0 < size ≤ 10,737,418,240` bytes, both images and videos |
| Original | Immutable |
| Input buffering | No whole-source collection for large inputs |
| Output | Explicit bounded artifact budgets; never implicitly unlimited |
| Execution | Isolated, resource-constrained decoder and validator processes |
| Work | Bounded parsing, frame/pixel/sample operations, duration and retries |
| Publication | Requires trusted verification and source-generation fence |

### Initial tunables

Start conservatively, then adjust using measured fixture results:

| Setting | Initial proposal |
|---|---|
| Identification prefix | 64 KiB |
| Additional identification reads | Up to 4 MiB / 32 requests |
| Streaming chunk | 1–4 MiB |
| Parsed movie header | 64 MiB, matching existing policy |
| Ordinary still decode | Existing 40–64 MP guarded range |
| Ordinary animation | Existing bounded frame/cumulative-pixel profiles, expanded only through tested streaming paths |
| Video duration | Three-hour full verification profile initially; separate capability for longer inputs |
| Video decoding | Existing resolution, allocation and cumulative frame/pixel checks, with separate higher-capacity classes |
| Output video | Existing 16 GiB per-file / 32 GiB aggregate processing ceilings |
| Retry attempts | Three transient attempts with backoff |
| Background backfill | Initially at most one-quarter of available capacity |

**Input acceptance and decoded-work feasibility are different.** A valid 10 GiB tiled image may be straightforward to preview, while a tiny maliciously oversized image may exceed safe decoding limits.

### Large-image execution

Do not run 10 GiB inputs through `collect()`, `readFile()`, unconstrained Sharp metadata parsing or unbounded vertical animation stacks.

Implement:

- Bounded header/directory parsing with overflow-safe arithmetic.
- Isolated preliminary metadata probing.
- Decoder-specific scaled decoding where available.
- Sequential scanline/strip/tile processing.
- Bounded tile caches and downsampling accumulators.
- Maximum dimensions, decoded channels, bit depth, tile count, metadata and aggregate pixel work.
- Independent reference generation at target resolution for verification.

For giant images lacking a supported bounded decode path, try an independently valid intended preview representation. Otherwise report `DECODE_BUDGET_EXCEEDED`, not `CORRUPT`.

### Scratch and scheduling

Reserve per job:

```text
source staging
+ maximum planned output
+ maximum intermediate working storage
+ validation overhead
+ filesystem safety margin
```

Use actual same-filesystem reservations, available space and concurrent job commitments. Do not assume every image job fits the current 512 MiB default.

Reuse `workers/scratch-capacity.ts`, rendition output budget logic and shared host admission. A video profile allowing a 10 GiB source and 32 GiB aggregate output already requires at least 42 GiB before additional temporary overhead.

Prefer a single immutable staged source shared read-only between rendering and verification when they run on the same trusted host. Use streaming/ranges where possible. Do not create full-size source copies for header repairs.

Use private exclusive files, restricted permissions, backpressure, output-volume enforcement during writes, cancellation cleanup and orphan sweeps.

Never bypass memory controls simply to process a difficult source. Capacity shortages defer work without misclassifying media.

---

## 11. Worker and capability integration

Initially implement recovery using trusted built-in execution and trusted server validation, respecting existing routing restrictions.

For off-host execution:

- Extend `contracts/worker/v2/PROTOCOL.md`, OpenAPI schemas, discovery, backend routing, task limits and corresponding SDKs.
- Either introduce explicit `image.recovery` and `video.recovery` processing tasks or a strictly versioned recovery operation on rendition tasks. Prefer explicit tasks to prevent legacy renderers claiming new work.
- Require explicit matching capabilities: adapter/profile version, input kind, format, maximum input bytes, decoded-work class, output profiles and supported track features.
- Require existing owner grants, lease renewal and authenticated streamed input/output.
- Never infer recovery capability from ordinary rendition support or an absent capability descriptor.
- Keep provider credentials and publication authority on the backend.
- Keep recovery independent of optional AI.

Do not increase ordinary AI, thumbnail, compression or legacy image-worker memory limits to match recovery inputs.

External-only deployments must wait for permitted recovery capacity; never silently run a prohibited local renderer.

## 12. Publication and consumption

### Private artifact publication

Use a separate recovery artifact namespace beneath configured private durable storage, reusing the fsync and atomic publication patterns from `renditions/worker-publish.ts`.

1. Render only into an unpublished attempt workspace.
2. Verify artifacts and generate a server-owned manifest.
3. Sync files and directory metadata.
4. Publish into a versioned immutable artifact directory.
5. In a transaction, recheck the live lease, source, owner and existing publication, then advance the active pointer.
6. Clean abandoned attempts and unreferenced directories through a reconciler.

Never point a database row at an incompletely written artifact.

Repaired derivatives should not disappear merely because the ordinary rendition cache is evicted. Either retain them under a separately accounted durable quota or automatically regenerate them from the verified plan before reporting them ready again. Never discard the original or an existing healthy derivative to make an unverified attempt fit.

### Integrate existing services

Add a common resolver returning original source identity plus effective presentation and access policy.

Use it in:

- `files/file-route-preview.ts`
- `renditions/delivery.ts`, `queue.ts`, `session.ts`
- `media/queue.ts`, `delivery.ts`
- `files/file-route-listing-query.ts`
- `gallery/gallery.routes.ts`
- `library/album-library.ts`
- manual frame selection and poster/storyboard generation.

Serve a small presentation descriptor in owner-facing file and preview responses:

```json
{
  "kind": "video",
  "status": "ready",
  "outcome": "partial",
  "mimeType": "video/mp4",
  "durationMs": 51830,
  "missingAudio": false,
  "hasMissingIntervals": true,
  "presentationVersion": "opaque-version"
}
```

The example is illustrative, not a classification of the diagnosed file.

Update `frontend/src/lib/media-manifest.ts`, `lib/preview.ts`, `modules/files/mapping.ts`, the media viewer, gallery and player source-selection paths to prioritize the verified presentation.

Prevent direct-provider fallback from bypassing a recovery restriction. In particular, the current viewer can prefer a direct S3 URL over the remux; that preference must be conditional on the presentation policy.

The original download remains a separate authenticated attachment operation.

### Privacy and source scope

Private recovery is owner-scoped by default. Do not automatically expose partial or editorially ambiguous recovery artifacts through public shares. Public delivery must independently check active share capability, expiry, revocation and explicitly safe presentation scope.

Access control must cover every manifest, image, range, segment, poster, thumbnail and cache hit.

Ensure older thumbnail, raw-preview, manual-frame and AI paths cannot bypass a known restricted presentation. Only use a verified authorized view for derivative generation. AI remains subject to its existing consent, source and lease checks and receives bounded previews only.

### Compression coexistence

Keep `compression/queue.ts` and `compression/publication.ts` separate.

- Normal healthy media may continue through separately authorized compression.
- Recovery never enables compression or changes the owner’s compression mode.
- A recovery result must never be automatically promoted through the replacement path.
- Block automatic destructive replacement of damaged or partial sources.
- A legitimate independent source replacement supersedes that generation’s recovery work and invalidates its active delivery pointer.

---

## 13. Progress, retry and error semantics

Expose measured stages:

```text
Checking upload → Identifying → Inspecting media
→ Repairing / Converting → Verifying → Ready
```

Report actual source bytes transferred, decoded work units, completed frames, verified frames and output bytes where measurable.

Do not calculate ETA from a damaged declared duration. Use indeterminate progress until a trustworthy work total exists.

Record structured reasons, including:

```text
UNSUPPORTED_FORMAT
UNSUPPORTED_DECODER
UNSUPPORTED_FEATURE
ENCRYPTED_MEDIA
AMBIGUOUS_PRESENTATION
INCOMPLETE_STRUCTURE
MISSING_MEDIA_BYTES
TIMELINE_UNPROVEN
PARTIAL_IMAGE
PARTIAL_ANIMATION
PARTIAL_VIDEO
PARTIAL_AUDIO
DECODE_BUDGET_EXCEEDED
INSUFFICIENT_SCRATCH
SOURCE_CHANGED
PROVIDER_UNAVAILABLE
VALIDATION_FAILED
```

Retry transient provider, lease, worker and infrastructure failures with bounded backoff. Capacity deferral should not consume a media failure attempt.

Persist deterministic classifications and attempted adapters. Do not retry identical failed work indefinitely across reloads or restarts. An adapter or capability upgrade may reopen only relevant outcomes.

Never log filenames, raw media, provider response bodies, raw decoder diagnostics, access tokens or sensitive metadata.

---

## 14. Automatic selective backfill

Extend beyond `compression/recovery-retry.ts`, which currently covers only a small subset of skipped compression jobs and does not include the diagnosed `RECOVERY_FAILED` case.

Implement an owner-fair, checkpointed, low-priority recovery backfill selecting:

1. Active files with prior recovery/container/decode/normalization failures.
2. Failed or missing rendition and thumbnail results.
3. Previously size-rejected images between 64 MiB and 10 GiB inclusive.
4. Generic, missing or inconsistent MIME classifications.
5. Files for which a newly released adapter provides a previously unavailable capability.

For older files with entirely misleading MIME and no failure record, use a separate rate-limited bounded signature inventory. Identifying all such files is impossible using MIME-filtered queries alone.

Exclude deleted files, superseded generations, healthy existing presentations, active duplicate leases and previously terminal outcomes unaffected by the new capability.

Checkpoint after committed work; use stale-observation fencing, source reevaluation and unique job identities.

For the already-uploaded diagnostic case, automatically enqueue its current immutable source generation once the BMFF adapter and verification profile are enabled. No filename search, manual retry or user intervention is required.

---

## 15. Fixture and acceptance matrix

Maintain a machine-readable capability matrix generated from actual adapter registrations and passing fixtures, not a marketing list of file extensions.

Every advertised format should have at least:

- Healthy reference.
- Wrong MIME and extension.
- Generic MIME.
- Supported recoverable corruption.
- Unsupported or ambiguous corruption.
- Truncated bytes.
- Over-budget metadata or dimensions.
- Verification mutation test.
- Original preservation and authorization test.

### Required focused suites

| Suite | Critical cases |
|---|---|
| Identification | RIFF/BMFF/EBML ambiguity, fake MIME, audio with cover art, active content, unknown and conflicting signatures |
| Still recovery | JPEG scans, PNG CRC failures, orientation, alpha, ICC, damaged metadata, BigTIFF offsets, independently valid tiles |
| Animation | GIF disposal, WebP blending, APNG default image, AVIF sequences, loops, timing, truncated dependencies |
| Video recovery | MP4 overflow, intentional trim, genuine VFR, B-frames, fragmented MP4, Matroska damaged cues, AVI index loss, transport discontinuity |
| Audio | Multiple tracks, delayed start, priming, channel layout, missing audio sections, wrong language/default selection |
| Partial coverage | Missing middle GOP, dependent frames, incomplete still regions, no fabricated continuity |
| Source integrity | Truncated provider transfer, changed generation, mismatched digest, stale lease, deletion during publication |
| Resource controls | 10 GiB minus one, exactly 10 GiB, plus one; giant image headers; excessive dimensions; bounded memory and scratch; cancellation |
| Publication | Crash before/after rename and transaction, orphan cleanup, concurrent attempts, preservation of healthy output |
| Access | Wrong owner, revoked share, disconnected account, stale token, direct URL bypass, hidden edit content |
| Backfill | Duplicate scans, checkpoint restart, selective capability upgrades, no repeated deterministic failure |
| Frontend | No prompts, correct source selection, partial indicators, safe original download, no MIME-based misclassification |

Use generated fixtures, golden timelines/pixel references and fake provider streams. Include real bounded integration fixtures at the 10 GiB boundary in dedicated resource-controlled CI; sparse files alone do not prove transfer throughput or memory behavior.

For the AVC regression fixture, reproduce the exact 12-wrap arithmetic, 932 sample count, variable timing, bad outer length and independent edit ambiguity counterexamples.

Follow the repository’s focused `safe-check.sh` workflow for local checks; reserve expensive matrices and large-input tests for explicitly provisioned CI.

---

## 16. Delivery phases and release gates

| Phase | Deliverable | Go/no-go requirement |
|---|---|---|
| 0. Inventory | Capability registry, decoder self-tests, fixture catalog, resource model | Every existing identifiable family mapped to a supported profile or explicit unsupported reason |
| 1. Foundation | Durable jobs, verified source handling, byte identification, classification-only shadow mode | No upload regressions; exact size boundaries; no unauthorized reads or unbounded probes |
| 2. Presentation | Private artifact persistence, independent verification, frontend resolver, normal still/video paths | Healthy presentations match references; original unchanged; no direct-source bypass |
| 3. Core repairs | JPEG/PNG/GIF/WebP and BMFF repairs, including overflow adapter | All positive fixtures recover; intentional trims and ambiguous cases remain protected |
| 4. Expanded formats | Animated sequences, HEIF/TIFF, Matroska/AVI/transport recovery, multi-audio | Per-family verification and corruption fixtures pass before enabling each capability |
| 5. Large-input and partial | Guarded tiled/streaming image execution, explicit partial coverage, 10 GiB end-to-end | Real boundary transfers pass within enforced memory, scratch and timeout budgets |
| 6. Production rollout | Capability flags, selective automatic backfill and progressive enablement | No original mutations, unauthorized exposure, incorrectly labelled complete results or uncontrolled retry growth |

Roll out by adapter and outcome class, not a single broad recovery switch. Start with classification-only operation, then verified normal derivatives, deterministic repairs, and finally partial recovery.

Collect aggregate counts for identification, successful normal/repair/partial outcomes, unsupported features, validation rejection, provider bytes, resource deferrals, latency and storage consumption. Avoid sensitive labels.

Rollback must disable new attempts or individual adapters without deleting originals, invalidating unrelated healthy outputs or making previously verified artifacts inaccessible unless a safety issue requires quarantine.

## Final acceptance criteria

The feature is complete when:

- Both image and video inputs up to exactly 10 GiB are eligible throughout the upload and processing stack.
- Recognition is independent of extension and unreliable MIME.
- Every recognized visual format enters a bounded, explicitly registered recovery path.
- Complete, repaired, partial and unavailable outcomes are distinguishable and independently justified.
- Associated audio and presentation timing are preserved or explicitly reported as incomplete.
- No recovery operation replaces an original, depends on savings or requests user approval.
- Unknown intent, encrypted content, missing bytes and unsupported decoders never result in misleading success.
- Owner, source generation, privacy and resource limits remain enforced throughout.
- Previously failed eligible uploads are automatically reconsidered when relevant capabilities become available.

**Read-only consultation completed.** No files changed, no deployments or live-provider operations performed, and no tests executed.
