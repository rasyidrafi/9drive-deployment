# Compression workers

Run the [external compression worker](../../9drive/workers/README.md) on a trusted machine with separate media scratch, locked dependencies and the required decoders. Register the owner-scoped tasks `image.compress` and `video.compress`. Include its ID in the API's comma-separated `TRUSTED_COMPRESSION_WORKER_ID`. Keep the token private on the worker. Check its heartbeat, advertised formats, scratch capacity and route.

## Direct transfer

1. Uploads enter the verification queue. The pinned worker reads the original directly from S3, hashes it and probes the content. A manual compression request can wait for that verification.
2. The compressor reads the original through a source-pinned GET and verifies its digest before encoding.
3. Upload a verified candidate through signed multipart operations. The API confirms parts with S3. The worker reads the completed output back from S3 and verifies its SHA-256. The API rechecks owner, grant, lease, source, output identity, size and proof before publication.
4. Verified automatic replacement or review approval publishes the output before retiring the source. Rejection or failure keeps the original.

## Upgrade

Drain leases before updating the API, database and external workers together. Back up MySQL and configuration first. Use the [transfer guide](../../9drive/docs/storage/transfers.md) for coordinator setup. For a coordinated historical retry, record an exact UTC cutoff before the upgrade. Once matching workers are online, run `bun src/scripts/retry-compression-upgrade.ts <UTC-ISO-cutoff>` from the new backend. It reopens eligible pre-cutoff skipped jobs with unchanged sources. Never reuse an ID for another owner or store permanent S3 credentials on a worker.
