# 9Drive audit — issues worth fixing

> **Historical audit.** All six groups were addressed in application `8a3ef03`. The replays below describe the pre-fix revision, not current behavior. Regression tests live in `9drive/backend/tests` and `9drive/frontend/tests`.

**Start with batch downloads.** The actual ZIP route returned HTTP 200 with a readable but incomplete archive when one provider request failed. A different failure, a read error after streaming began, ended the isolated Node process. Both belong in one fix: handle all input and archive failures, and never report a partial download as complete.

## Recommended order

| Priority | Reproduced behavior | Practical change |
|---|---|---|
| 1 | [Batch ZIP](verify-media.md): one of two files missing, or even zero entries, with HTTP 200. A midstream source error escaped the handler. | Validate the selection before output and abort the whole transfer on a failed input. |
| 2 | [Google sync](verify-sync.md): after a successful move, unchanged Drive metadata put the file back at root. In a separate trash → sync sequence, an enabled share returned metadata again. | Preserve virtual placement. Explicitly decide whether sync should restore share visibility; the replay does not show a revoked link working. |
| 3 | [Drive listing](verify-listing.md): a 10,000-file fixture produced 5.23 MB of JSON and took 89 ms locally **before** counting database or network work. | Page the listing and move global sort/filter semantics server-side. This benefits every initial load of a large library. |
| 4 | [Session renewal](verify-sessions.md): a temporary HTTP 503 on refresh erased all three local session entries. | Retain credentials on transient errors; clear them on definitive rejection. |
| 5 | [Date filtering](verify-ui.md): selecting the same start and end day sent identical midnight timestamps. | Use the following midnight as an exclusive upper bound. |
| 6 | [S3 compression](verify-compression.md): two promotions for one account in one maintenance pass performed two full bucket scans. | Coalesce quota refreshes per account per pass, keeping object checks intact. |

## Evidence standard

Reviewed deployment `92166f5` and pinned application `1367af4`. Eighteen GPT‑6.3 Astra Low assignments ran in waves, at most six concurrently. The sweep included storage, uploads, sync, sharing, media, UI, sessions, workers, AI indexing, database queries, deployment and compression. Only reproduced behavior with a practical fix made this list. No speculative backlog or severity counts from overlapping reviews.

Each linked report includes an offline replay, source locations, observed result and limits. Run snippets from the indicated directory with the checked-out dependencies. Replays assert or print **current behavior**, not post-fix acceptance. The ZIP stream case intentionally fails in a disposable process. In addition, 56 targeted backend tests passed across media queue, rendition queue/delivery, S3 multipart/session/streaming, upload expiry and Google session/streaming. Those passing tests do not establish coverage of the failure cases above.

No production traffic, live cloud accounts, live MySQL, or deployed infrastructure were used. Priorities reflect workflow impact and fix value, not measured incident frequency. No application code changed.
