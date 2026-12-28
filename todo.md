# Deployment TODO

- [ ] After deploying the media dimensions feature and applying its database migration, run a one-time backfill for existing images and videos missing width or height. Save the dimensions to the database only; leave source files, hashes, and checksums unchanged. No recurring job or queue.

## Current limitations

- Video AI processing is currently limited to 4 frames per video.
