# TODO

## Google Drive — all functionality untested against a live account

Mocked tests do not verify real Google Drive behavior. Use a disposable account and dummy files only.

- [ ] Verify account connection, token refresh, reconnection, disconnection and quota reporting.
- [ ] Test uploads and resume, sync, folder operations, previews, downloads, sharing, Trash, restore and permanent deletion.
- [ ] Verify thumbnail generation, authorized AI processing and compression with real Drive files.
- [ ] Keep Google Drive compression disabled until stale `If-Match` ETags reliably block both PATCH and DELETE. Edit the original directly in Drive during review and confirm replacement aborts without losing the newer version.
- [ ] Check staging visibility, concurrent sync, interrupted uploads, review expiry, cleanup and replacement in the original folder. Confirm the replacement is published and validated before retiring the original.
