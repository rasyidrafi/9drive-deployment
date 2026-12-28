# Deployment TODO

- [x] After deploying `ce370ffd` on Ono and applying the media dimensions migration, backfilled 103 files (4 images and 99 videos). Verified that no active images or videos were missing dimensions. Only database metadata was updated; no recurring job or queue was created.

## Current limitations

- Video AI processing is currently limited to 4 frames per video.
