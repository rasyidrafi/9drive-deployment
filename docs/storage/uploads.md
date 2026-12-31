# Direct uploads and cleanup

The browser and API-key clients upload every file through signed HTTPS S3 multipart operations, including single-part files. The default file limit is 10 GiB (`10737418240` bytes). Set `client_max_body_size 1m` on both [frontend](../../9drive/frontend/nginx.conf) and [host](../../nginx/9drive.conf.example) proxies. Only JSON control requests go to the application. Never increase an ingress limit to accommodate a file.

## Required storage behavior

- Use an HTTPS S3 endpoint on its own origin. Permit browser GET, HEAD and PUT from the explicit application origin. Permit `Range`, `Content-Type` and `x-amz-checksum-sha256` as appropriate, and expose ETag, Content-Range, Content-Length and the checksum. Preserve the signed authority, content length, path and query parameters.
- Support multipart initiation, part listing, completion, abort, conditional reads and writes, strong ETags, and metadata operations. A missing checksum response requires independent whole-object verification by the authorized worker. A mismatching reported checksum fails the transfer. An ETag identifies a generation and never substitutes for a file digest.
- Follow the [resumable API](../../9drive/README.md). If storage confirmed a PUT but the acknowledgement is lost, reconcile status and retry the same acknowledgement; do not resend confirmed bytes. If the PUT itself was ambiguous, consult status before retrying the part. Send signed request headers directly to storage. Never forward application cookies, API keys or bearer tokens.
- For uploads and compressed output, the API matches the expected part number in the provider's listing. If the gateway ignores the marker, the API can request one additional page. Missing, duplicate or mismatched parts never advance the acknowledged offset.
- Explicit signing or capability failures require a compatible account or corrected bucket policy. An offline verification worker leaves the file pending. The API never reads an object to unblock a job.

## Managed S3 quota

The configured S3 limit applies to bytes managed by 9Drive. Admission uses database records for files (including Trash), active multipart reservations, compression copies, private artifacts, and declared archives. Publication replaces a reservation with the published file; confirmed cleanup releases it. Account-level locking prevents competing writers from spending the same space.

Bucket-wide S3 listings run as background audits, including those requested with a manual refresh. Their cached estimates are not used to admit uploads. An account scan has a separate lease and bounded deadline; provider failures defer the next scan with jittered backoff, and a manual refresh does not bypass that cooldown. This limits app-side work, not concurrency inside the gateway. Objects written outside 9Drive, or left without a database record, are not covered by the managed cap. Use a provider-enforced limit if you need a hard cap across all writers, or dedicate the bucket to 9Drive to avoid untracked external writes.

## Incomplete S3 multipart uploads

Browser checkpoints expire after 24 hours. Every 30 seconds the backend checks for sessions idle for 48 hours and for pending cancellations, using bounded batches and time budgets. If S3 initiation may have succeeded but no upload ID was recorded, cleanup checks after the 15-minute operation lease. Keep bucket credentials valid until the backend confirms cleanup and releases quota reservations. Investigate `multipart_expiry_failed` and `multipart_expiry_unavailable` without logging credentials or upload URLs.

Provider parts can still incur charges after outages or failed cleanup. Add a lifecycle rule scoped to the actual prefix. Choose a duration longer than 48 hours **and** the longest active upload, measured from initiation, not the last part. Object expiration at the source prefix can delete completed files. Keep temporary ZIP expiration isolated to `.9drive-private/archives/`.

```json
{
  "Rules": [
    {
      "ID": "9drive-abort-incomplete-multipart",
      "Filter": { "Prefix": "9drive/" },
      "Status": "Enabled",
      "AbortIncompleteMultipartUpload": { "DaysAfterInitiation": 7 }
    }
  ]
}
```

`put-bucket-lifecycle-configuration` **replaces every rule**. Inspect and merge existing rules first. Use read-only inventory for operations on an authorized bucket.

```sh
aws s3api get-bucket-lifecycle-configuration --bucket YOUR_BUCKET
aws s3api list-multipart-uploads --bucket YOUR_BUCKET --prefix 9drive/
```

If the provider lacks lifecycle support, check unfinished uploads periodically. Provider cleanup cannot release application quota holds.
