# Visual media AI: animated images and face-only video

## 1. Product decisions

Animated WebP and GIF are images. They use the same task settings, grants, taxonomy and consent rules as static images. The user gets one result per file/task/profile, not a collection of frame jobs. Videos are different: **the only permitted video AI task is `face.analysis`**, and the deployment must explicitly enable it. The purpose is face detection and biometric embeddings for People grouping.

| Feature | Static image | Animated GIF / WebP | Video |
|---|---|---|---|
| Classification | One preview | Up to four distinct frames locally; one representative frame for managed cloud | Denied |
| Semantic embedding | One image vector | One pooled image vector | Denied |
| Caption | One preview | One representative frame, not a motion description | Denied |
| Object detection | One preview | Detections across sampled frames | Denied |
| OCR | One detailed preview | Text merged across sampled frames | Denied |
| Face analysis | Separate biometric consent | Same consent, sampled frames | Deployment enabled **and** explicit video and biometric consent |
| Future tasks | Subject to image policy | Same as static images | Denied unless the backend policy is deliberately changed |

No semantic search over video frames, scene vectors, audio, transcription, action classification or general video AI. Applying an image task to the video's poster is not a workaround. Ordinary thumbnails, compression, playback and media indexing are separate from AI and remain available.

**Development constraint:** this is a fresh installation. Maintain one active schema, SDK and protocol. Change producers, consumers, fixtures and tests together. Do not add compatibility readers, old result shapes, mixed-version routing or migration-time data conversions for nonexistent production data. Keep the shared Prisma migration history so both core and AI builds install from an empty database.

## 2. Implementation map

| Area | Implementation |
|---|---|
| Eligibility | [Media task policy](../9drive/backend/src/modules/ai/media-task-policy.ts), [manual jobs](../9drive/backend/src/modules/ai/admin-service.ts), [automation](../9drive/backend/src/modules/ai/automation-service.ts) |
| Scheduling | [Job service](../9drive/backend/src/modules/ai/job-service.ts), [worker contract](../9drive/contracts/worker/v1/PROTOCOL.md) |
| Source and input | [Visual frame preparation](../9drive/backend/src/modules/ai/still-preview.ts), [selection](../9drive/backend/src/modules/ai/frame-selection.ts), [leased input](../9drive/backend/src/modules/ai/input.routes.ts) |
| Shared media primitives | [Sampling](../9drive/backend/src/modules/media-frames/sample.ts), [composition](../9drive/backend/src/modules/media-frames/animation.ts), [quality scoring](../9drive/backend/src/modules/media-frames/frame-score.ts), [native video reader](../9drive/backend/native/video.c) |
| Inference | [Worker transport](../9drive/worker/nine_drive_worker/client.py), [runner](../9drive/worker/nine_drive_worker/runner.py), [aggregation](../9drive/worker/nine_drive_worker/aggregation.py), [SigLIP](../9drive/worker/nine_drive_worker/siglip.py) |
| Results | [Validation](../9drive/backend/src/modules/ai/tasks.ts), [People](../9drive/backend/src/modules/ai/people/repository.ts), [face crops](../9drive/backend/src/modules/ai/people/thumbnail.ts), [vector reconciliation](../9drive/backend/src/modules/ai/vector/source.ts) |
| Controls | [Machine Learning settings](../9drive/frontend/src/modules/ai/settings-machine-learning.tsx), [file details](../9drive/frontend/src/modules/ai/file-image-tasks.tsx) |

```text
owner request / upload policy / explicit backfill
  → file ownership, status, source MIME, allowed task, grant and consent
  → MySQL job → worker claim with concrete execution model and live lease
  → backend reads bounded source ranges and prepares static WebPs
  → bind ordered frame digests to this attempt → recheck authorization
  → worker inference → one validated result → MySQL
  → optional asynchronous vector reconciliation and People processing
```

Core media helpers have no worker, model or policy dependency. The AI module consumes them without changing the renderer's default 384-pixel poster contract. MySQL owns jobs; Redis is not a required frame store. There is no public frame URL or persistent frame cache.

## 3. Image and animation processing

1. Validate declared and received size, MIME/container and available source validators. Restrict Sharp to approved raster loaders. Bound downloads, rendering, concurrent work and cancellation. Never pass provider URLs or source credentials to workers.
2. Static images produce one oriented, metadata-stripped WebP. For GIF and WebP, inspect the actual container rather than assuming every such file is animated. Compose one presentation cycle, respecting delays, deltas, transparency, blend/disposal and orientation. Never repeat cycles to fill a quota.
3. Sample by display time, up to eight candidates. Reject incomplete animation composition for AI rather than silently treating frame zero as complete coverage. Native decoding and candidate selection are bounded even if only one output is needed.
4. Rank animation candidates for visual quality. Seed with the best, then prefer distinct frames covering different times. Compare colors and alpha; OCR checks exact differences so small changes have a chance to survive. Deduplicate encoded repeats and send in chronological order. A single surviving frame is a valid input.
5. Use a maximum edge of 384 for ordinary tasks and 1536 for OCR and faces. Detailed inputs come directly from the composited canvas, not from enlarging the poster. Use smaller copies for quality scoring. Never upscale.
6. Captions and managed cloud classification use one smart frame. Additional moments are not silently transmitted to the cloud service. An image caption is not evidence of motion or event order.

**Example:** a GIF opens black, then shows a person and a cat, then freezes. Local classification can use both the person and cat observations, while duplicates of the freeze do not get repeated votes. The same content in MP4 must never emit `person`, `cat` or any other classification label.

### Limits

| Resource | Bound |
|---|---|
| GIF/WebP source | 16 MiB, 240 animation frames, 160 million decoded pixels; see [timeline](../9drive/backend/src/modules/media-frames/timeline.ts) for shared limits |
| Selected inputs | One to four static frames; ≤2 MiB each; sequence JSON ≤12 MiB in the SDK |
| Backend rendering | Four total slots, at most one video at a time per API process; animation composition serialized; cancellation and 15-second render deadline |
| Video provider I/O | [Shared budget](../9drive/backend/src/modules/media-frames/budget.ts): 8 MiB, 12 requests and 1 MiB per range, including probing |
| Spatial results | At most 16 face entries, 64 objects or 256 OCR lines per job, not per frame |

Oversized or invalid input must not fall through to an unbounded decoder. A changed provider revision, malformed range, cancelled request or stale lease cannot deliver a result from the old source.

## 4. Worker and result contract

Use the single current `/worker/v1` API. The task determines the per-frame rendition. `GET /jobs/{id}/input` returns `image/webp` for one frame or `application/json` with `{ "frames": ["<base64 WebP>", "<base64 WebP>"] }` for two to four. The SDK exposes `frames(lease)`; the plugin still operates on one decoded image input at a time unless it implements score-level aggregation. The runner owns frame indices, bounds and the final completion.

- A live lease is bound to the owning user, worker session, exact execution grant and attempt. Claims clear the previous manifest. The backend conditionally binds an ordered array of SHA-256 digests; repeated reads cannot substitute different pixels. It rechecks the lease and file after preparation and before sending data.
- All face, object and OCR line entries require a zero-based `frameIndex`, including `0` on a single frame. Reject invalid types, negative indices, indices above three, and references not present in the leased digest array. A spatial result without its input cannot supply valid boxes.
- Workers never receive originals, audio, provider paths, credentials or stored results. Do not log inputs, digests, results, face coordinates, tokens or OCR text. Private admin summaries must never return raw biometric or image embedding vectors.
- Keep the pinned taxonomy at job creation, and the concrete execution model and revision at claim. Classification, caption, detection and OCR are task-routed. Image embeddings and face analysis remain model-pinned. Retry an entire attempt rather than mixing predictions from different workers or revisions.

### Aggregation rules

| Task | File-level behavior |
|---|---|
| SigLIP classification | Pool root and child scores before taxonomy truncation. For multiple frames use the mean of the two best scores multiplied by `0.8 + 0.2 × support`, where support is the fraction meeting the match threshold. This avoids turning tiny raw SigLIP scores into large artificial probabilities. Apply hierarchy, terminal fallback, child and total-node limits once. |
| Other classification plugins | Merge observed labels and children under the pinned taxonomy; missing predictions are not measured zeros. Do not mix the terminal fallback with concrete labels. |
| Image embedding | Normalize each vector, average across distinct frames, normalize again. Reject inconsistent dimensions, non-finite values and degenerate pooled vectors. Preserve the single-image vector when only one frame is analyzed. |
| OCR | Merge in display order. Compare normalized whitespace, keep original text, preserve changed digits and enforce line/text limits. Only emit spatial lines when their boxes exist. |
| Objects | Prefer higher-scoring repeated observations of the same label with strong box overlap. Do not collapse two co-visible instances. |
| Faces | Compare overlapping observations across frames using a conservative cosine threshold and retain the stronger observation. Keep uncertain matches separate. This is within-file duplicate suppression, not identity assignment or continuous tracking. |

File details suppress static overlay controls when results combine multiple frames. A saved People crop resolves its detection's frame digest and regenerates the same authorized canvas. If the exact bytes cannot be reproduced, fail closed rather than apply coordinates to another moment.

## 5. Video: opt-in face inputs only

1. The backend requires `VIDEO_FACE_ANALYSIS_ENABLED=true`. It defaults to false in both Compose configurations. The switch does not override `AI_ENABLED`, authorize a user or enable any other video task. Share the media decoder's MP4, QuickTime and WebM format list.
2. Require the pinned `face.analysis` grant. Manual enqueue, backfill, retry and reprocessing require `faceConsent:true` and `videoFaceConsent:true` for video. Reprocessing also requires its general confirmation. A mixed batch skips ineligible videos; an explicit disallowed video request is rejected.
3. Automatic video work requires general automation consent, enabled face settings, biometric consent and separate video permission. Record the effective time so opt-in does not scan earlier uploads. Revoking video automation cancels affected pending automatic leases, not unrelated image jobs. Disabling the deployment switch blocks claims, frame access and late video completions.
4. Select samples for time coverage, not poster quality or a semantic model. Use the bounded native decoder at the detailed edge. Require valid inclusive ranges and a stable strong ETag when multiple provider ranges are needed. No full-download retry outside the budget. The normalized `Frame.time` is not seconds; zero can mean unknown.
5. Run face detection and extract a separate embedding for each retained face. An empty face list is valid. Never request a fallback description, pooled video vector or object category. Store the model revision, box, score, frame index, digest and face vector through the same job result as for photos.
6. The People and vector queries admit only consented video face jobs. Face indexing and People grouping still have independent controls. Do not mix model spaces merely because dimensions match. Permanent deletion must remove the source job and derived entries via the existing [vector](../9drive/docs/vector-index.md) and [People](../9drive/docs/people.md) lifecycle.

**Coverage limitation:** all durations currently use a single bounded sampling pass. Four observations cannot guarantee detection of every person, especially in long clips. An empty result means “no faces found in sampled frames,” not “no people in this video.”

## 6. Schema and deployment checklist

- Apply the shared [migration](../9drive/backend/prisma/migrations/20270106000000_video_face_consent/migration.sql). `AiAutomationPolicy` stores video consent and effective time. `AiJob` stores the per-job consent and ordered frame digests. No new job identity, frame table, old-result conversion or automatic historical sweep.
- Rebuild the API, native helper, web app and Python workers as a coordinated release. The native helper takes size and edge; the SDK must decode both input content types and submit spatial frame indices. Managed local workers installed separately from Compose must also be refreshed.
- Keep video off by default. To test, enable the deployment switch, select a pinned face worker, and use **Try one video** with explicit consent before enabling automatic processing. Use the separate backfill confirmation for an existing library.
- Verify that disabling video leaves normal image AI, thumbnails and compression available. Turning off future work is distinct from deleting existing biometric results. Use result deletion and the normal cleanup paths when erasure is required.

## 7. Validation and remaining work

| Check | Evidence / procedure |
|---|---|
| Backend | `cd 9drive/backend && npm run test:ai` with the current native helper in `PATH`. Run the media animation, video reader and renderer tests too. Test malformed frames, lease replacement, mismatched source size/ETag, resampling and crop mismatch. |
| SDK | `cd 9drive/worker && python3 -m unittest discover -s tests`. Test transport caps, ordered aggregation, duplicate suppression, co-visible people and malformed spatial results. Run optional real-model tests in their isolated environment. |
| Frontend | `cd 9drive/frontend && npm run test:ai`. Verify switch-off behavior, fresh consent per manual action, backfill pause/resume, animated disclosure and multi-frame overlays. |
| Isolated integration | `cd 9drive && bash e2e/run.sh visual` builds a disposable Compose stack with video enabled. Upload synthetic WebP and MP4 through S3, exercise all six animation tasks, deny unauthorized video requests, validate repeated input fetches, reject invalid frame indices, and confirm the only video result is face analysis. This uses synthetic predictions, not an accuracy benchmark. |
| Broader regression | `bash e2e/run.sh ai` exercises the full app and external worker smoke flow. Keep failures of unrelated upload/browser fixtures distinct from visual integration results. |

### Follow-up milestones, not current guarantees

1. **Quality evaluation.** Use authorized GIF/WebP pairs with blank intros, dark scenes, stickers, variable delays, short appearances, changing subtitles and moving faces. Compare first, smart, two and four samples offline on the same models. Report macro/micro F1, brief-object recall, precision, retrieval Recall@10/MRR, face recall, duplicate rate and false merges. Split by source to prevent near-duplicate leakage. Calibrate thresholds on a development set and validate on held-out sources.
2. **Performance.** Measure cold/warm p50/p95 preparation and inference time, provider bytes, peak RSS, GPU memory, retry rates and queue age. Test concurrent backfill and uploads. Evaluate true batched inference against the current bounded per-frame execution before adding model-specific batching.
3. **Long-video face coverage.** If four samples are insufficient, add bounded windows and durable progress keyed by source and pinned face model. Maintain a file-wide budget across windows, deduplicate conservatively across overlaps, test variable frame rates and return explicit coverage. Do not add scene embeddings or other video AI.
4. **Optional animation-only improvements.** Evaluate a temporal caption model for ordered GIF/WebP inputs, more sensitive text-change sampling and opt-in policy controls for sample count. Do not infer actions from independent still predictions. Any extra external data transfer needs separate review.
