# Filen S3 compatibility evaluation

Plan for an isolated, nonproduction evaluation of Filen CLI 0.3.1 using its rclone 1.74.4 S3-serving path through a gofakes3 gateway. Treat this as one integrated upload stack, not two independent uploading clients. This is a test plan, not a run report. Use only a disposable bucket and deterministic, synthetic fixtures; do not use a live provider or change production settings.

## Known contract and open questions

9Drive preview proof uses `HEAD` size and a nonempty strong ETag (plus a non-null version ID when available); it does not treat ETag as a content hash. Compression writes staged objects in 16 MiB multipart chunks, completes with `If-None-Match: *`, and uses `If-Match` for reads and deletes ([proof](../../9drive/backend/src/modules/ai/s3-proof.ts), [compression S3 operations](../../9drive/backend/src/modules/compression/s3.ts), [multipart completion](../../9drive/backend/src/modules/compression/s3-multipart.ts), [range reads](../../9drive/backend/src/modules/compression/s3-read.ts)).

Prior observations on a Filen S3 endpoint include working multipart uploads, `411 MissingContentLength` with default upload checksums in one client, `501` for versioning, and range responses using `200` with `Content-Range`. These are endpoint observations, not guarantees for these client versions or gofakes3.

The gateway’s ETag hash selection and VFS writeback/cache behavior are gateway-side settings, independent of client request checksums. Verify whether the gateway exposes an ETag hash setting and which values it documents (including MD5 default, `auto`, or BLAKE3 only if actually supported). Separately observe the integrated client’s request checksum headers and behavior. Do not infer either setting from an ETag. Also verify whether ETags remain useful validators after same-size overwrites.

## Run conditions and fixtures

Pin and record the exact Filen CLI, bundled/used rclone, and gateway version/build, OS, gateway configuration, and bucket addressing style. Inspect the gateway’s own help/configuration for ETag hash and VFS writeback/cache settings; record exact documented settings or mark them unsupported. Separately record observed client request checksum headers. Do not invent flags or infer a checksum algorithm from an ETag.

Use deterministic synthetic bytes for: a small single-request object; an object large enough to force multipart in the tested client and larger than 16 MiB; and two different payloads with the same byte length for overwrite checks. Use synthetic or public test image/video fixtures for the app compression case. Record fixture size and source SHA-256. Keep sanitized method, status, relevant checksum/conditional headers, ETag, version ID, and Content-Range; redact authorization and secrets.

For every write, issue S3 `HEAD` and `GET` immediately, then repeat after the gateway’s documented VFS writeback has completed and its cache has expired or been evicted using a documented gateway-side method. A fresh S3 client alone does not bypass gateway cache. Record the exact gateway-side action/settings and elapsed time. Do not invent cache-control flags; if expiry/eviction cannot be established, mark the post-expiry check unverified.

## Test matrix

| Case | Procedure | Evidence to record |
|---|---|---|
| Client request checksum | Through the integrated Filen/rclone path, upload the small fixture with its normal request behavior. Record request checksum headers, if present, separately from gateway ETag configuration. | Successful PUT; record the observed request checksum behavior. Do not label the ETag as the request checksum. |
| Single-request write | Upload the small fixture through the integrated stack. | Immediate and post-gateway-writeback/cache-expiry `HEAD` size and `GET` bytes match fixture SHA-256. Record ETag separately. |
| Multipart write | Upload the large fixture through the same integrated stack. Confirm actual multipart initiation, part upload, and completion in the gateway trace. | Immediate and post-gateway-writeback/cache-expiry `HEAD` and `GET` match source size and SHA-256. Record part ETags and final ETag without interpreting them as MD5. |
| Gateway ETag hash setting | Inspect the gateway’s documented setting exposure. For every supported mode, repeat the small and multipart cases with only the gateway ETag setting changed. Include default MD5, `auto`, or BLAKE3 only when the gateway build documents that value. | Exact gateway setting, resulting ETags, request checksum headers, and immediate/post-expiry size and SHA-256 results. Mark unexposed modes unsupported; do not invent options. |
| Same-size overwrite | Write payload A, then payload B of equal length to the same key. Issue `HEAD` and `GET` immediately and again after gateway writeback/cache expiry; also try a read using A’s prior `If-Match` validator. | Both GET checks match B’s SHA-256; size is unchanged; record old/new ETag and version ID. Stale `If-Match` must reject the read. The 9Drive proof tuple must change when the stored bytes change. |
| Conditional semantics | In the disposable bucket, try conditional create/completion with `If-None-Match: *` on an existing key, fresh and stale `If-Match` reads, and stale `If-Match` delete. | Existing-key create/completion and stale read/delete are rejected; fresh read succeeds; stale delete leaves current bytes intact. Record exact status/error and resulting object state. |
| 9Drive upload and compression | Point an isolated 9Drive test instance at the gateway. Upload a synthetic source, run its compression path with an output large enough to exercise multipart, then inspect the staged/published object and read it back. | App upload, conditional multipart completion, `HEAD` proof, conditional range `GET`, and conditional cleanup succeed. Output bytes match the app’s declared SHA-256 and size. No proof or conditional guard is disabled to accommodate the gateway. |

## Acceptance

Pass only when each tested write is visible immediately and after gateway writeback/cache expiry, and both GET results match the independently calculated source SHA-256. Report gateway ETag hash selection separately from client request checksum behavior. MD5, BLAKE3, or `auto` is a result only when the gateway documents that ETag mode and the observed output agrees; report unsupported modes as such. ETag is recorded as a validator, never accepted as the source SHA-256.

For 9Drive compatibility, strong proof must change after a same-size content replacement, stale conditional operations must not read or delete the replacement, and the app upload/compression path must complete with its existing proof and conditional checks intact. Any unsupported conditional behavior, missing strong validator, mismatch, or inability to establish gateway cache expiry is a failure or an explicitly unverified result, not grounds to weaken 9Drive’s checks. Report each matrix row as pass, fail, unsupported, or unverified; do not present this plan as evidence that a run occurred.

## Gateway contention and cancellation

Run this evaluation on the same gateway build and settings proposed for rollout, using a disposable bucket. Compare identical, bounded upload, HEAD, range GET and playback workloads: first with no audit, then with one representative paginated inventory scan. Record request counts, bytes, timing percentiles, time to first byte, timeout and retry counts, and gateway observations by operation. Start with one client and increase only to the planned workload budget. Never include signed URLs, keys, or authorization headers in shared traces.

Time the application control request, ingress, gateway queue, upstream Filen call, and response-body transfer separately. A stalled HEAD does not prove lock contention, and a web-ingress 403 is not a storage 403. Repeat with cancellation before headers and during a body read. Verify that the actual upstream work and occupied slot stop; an early client response alone is not evidence. If interactive latency still rises during a scan, isolate the inventory lane or schedule it separately and retest. A longer timeout does not isolate traffic.

Leave [abandoned-artifact reclamation](../../9drive/docs/storage/private-artifact-reclaim.md) disabled unless the exact endpoint has a verified hard end-to-end write/commit bound and qualifying visibility and conditional-delete behavior. URL expiry, cancellation acknowledgement, and two 404s alone do not prove that an already-started PUT cannot commit later.
