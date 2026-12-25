# TODO

## Google Drive — all functionality untested against a live account

Mocked tests do not verify real Google Drive behavior. Use a disposable account and dummy files only.

- [ ] Verify account connection, token refresh, reconnection, disconnection and quota reporting.
- [ ] Test uploads and resume, sync, folder operations, previews, downloads, sharing, Trash, restore and permanent deletion.
- [ ] **Google Drive media playback is still untested on a real account.** Verify private and shared image previews, direct video Range/seek, HLS generation, long playback across renewal and cancellation when closing the viewer.
- [ ] Test the optional Drive iframe signed in, signed out, with the wrong account and with third-party cookies blocked. Confirm manual “Play with 9Drive” recovery, unchanged Drive permissions, and revoked share denial for previously loaded segments.
- [ ] Verify thumbnail generation, authorized AI processing and compression with real Drive files.
- [ ] Keep Google Drive compression disabled until stale `If-Match` ETags reliably block both PATCH and DELETE. Edit the original directly in Drive during review and confirm replacement aborts without losing the newer version.
- [ ] Check staging visibility, concurrent sync, interrupted uploads, review expiry, cleanup and replacement in the original folder. Confirm the replacement is published and validated before retiring the original.
