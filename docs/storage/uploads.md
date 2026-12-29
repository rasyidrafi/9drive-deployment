# Upload limits and cleanup

Apply Prisma migrations before starting the backend. Cancellation requires the indexed `cancel_requested_at` column.

## Proxy settings

- Set the request ceiling to `MAX_UPLOAD_BYTES + 1 MiB` in the backend and both nginx layers ([frontend](../../9drive/frontend/nginx.conf), [host](../../nginx/9drive.conf.example)). For the default 10 GiB file limit (`10737418240` bytes) use `client_max_body_size 10241m;`. `10G` leaves no room for multipart headers. Existing environment files and deployed nginx configuration must be updated separately; reload all layers after changes.
- The ceiling covers the **whole form**, not each file. Use resumable uploads for larger batches. A proxy HTML 413 indicates an upstream limit; the API returns `UPLOAD_TOO_LARGE` for oversized declared or streamed bodies.
- Keep `proxy_request_buffering off;` and `proxy_buffering off;` throughout. Allow 60s for proxy connection and 3600s for inactivity. The backend caps total request and idle time at one hour, headers at 66s and keep-alive at 65s.

## Incomplete S3 multipart uploads

Uploads over 16 MiB use multipart. Browser checkpoints expire after 24 hours. Every 15 minutes the backend tries to abort up to 25 sessions idle for 48 hours. Keep bucket credentials valid until it releases quota reservations. Investigate `multipart_expiry_failed` and `multipart_expiry_unavailable` without logging credentials or upload URLs.

Provider parts can still incur charges after outages or failed cleanup. Add a lifecycle rule scoped to the actual prefix. Choose a duration longer than 48 hours **and** the longest active upload, measured from initiation, not the last part. Do not add object `Expiration`: it can delete completed files.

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

`put-bucket-lifecycle-configuration` **replaces every rule**. Inspect and merge existing rules first. Verify the result and outstanding uploads:

```sh
aws s3api get-bucket-lifecycle-configuration --bucket YOUR_BUCKET
aws s3api list-multipart-uploads --bucket YOUR_BUCKET --prefix 9drive/
```

If the provider lacks lifecycle support, check unfinished uploads periodically. Provider cleanup cannot release application quota holds.
