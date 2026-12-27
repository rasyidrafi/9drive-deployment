# Processing → Thumbnails

- [x] Apply image and video switches immediately. No Save changes or Discard buttons on this tab. Keep changes on other tabs independent.
- [x] Keep the visible **Storage** section heading above **Thumbnail cache**. Show total thumbnail cache usage on this server, with separate sizes for Images, Videos, and Faces (People). Sum raw byte counts before formatting.
- [x] Backend: retain the existing `mediaJob.outputBytes` total for compatibility. Split it by image/video and include the same user’s cached face crops (`aiPeopleThumbnail.image` byte lengths). Return the breakdown and total. Mockup values are illustrative.
- [x] Keep background and on-demand generation. The approved face row says “Show cropped faces in People when face analysis is enabled.”
- [x] Keep one **Generate missing** button under **Existing library**. Include missing image and video previews plus missing crops for already detected faces when People is enabled and authorized. Never trigger Face analysis or change consent. Keep automatic and on-demand generation; reuse the People worker and avoid duplicate work. When People is unavailable, describe only images and videos.
- [x] Under **Automatic thumbnail generation**, list Images, Videos, then Faces. Show read-only face status, not a switch. Remove the separate People heading, shortcut links, and 384 px WebP note.
- [x] Approved Thumbnails layout C: stack the three full-width rows on desktop and mobile, with 12 px vertical padding and no dividers between them. Keep section dividers before Existing library and Storage.

# Processing → Compression

- [x] Remove dividers between Images, Videos, and After compression. Keep the future-jobs note directly below After compression without a divider. Keep the divider before Space saved.
- [x] Autosave Compression immediately on toggle, mode selection, and valid size edits. Do not save blank or invalid sizes. Remove Discard and Save changes. Keep “Changes apply to future jobs only.” visible.
- [x] For Replace automatically, show “Verified files permanently replace originals. This cannot be undone.” in red as the After compression description, not a separate alert. Preserve the existing default.
- [x] Nest Settings (default, current autosave form), Review (pending copies), and History inside Processing → Compression. Preserve existing review and history functionality.
- [x] Below the future-jobs note in Compression → Settings, show **Space saved** using the Thumbnails → Storage layout. Match History: total savings from completed replacements only, broken down by Images and Videos.
- [x] Compression → Review: when no copies are pending, match the reference empty state. Below a thin divider, center the existing checklist illustration, the semibold heading “Nothing to review”, and the muted text “Compressed copies awaiting approval appear here for seven days.” Keep generous vertical spacing and omit the queue heading and actions.

## Review modal — still images (approved)

- [x] Open the comparison in a modal, not inline. Always show Original and Compressed side by side, equal responsive widths and matching height independent of image ratio. Center the entire image using object-fit: contain on near-black #121212. No cropping, zoom, slider, or ratio selector.
- [x] Keep filename, dimensions, format and size per copy, savings, expiry, inline deletion warning, outlined Keep original, primary Replace original and separate irreversible confirmation.

## Review modal — videos, animated WebP and GIF (approved)

- [x] Show Original and Compressed side by side in equal, responsive preview areas. Preserve each source aspect ratio with object-fit: contain, centered on near-black (#121212), with no cropping or layout shifts.
- [x] Reuse the Preview Video.js skin for each pane, including the animation adapter for animated WebP/GIF. Give each independent play/pause, seek bar, time and fullscreen. No linked playback, settings, captions or extra controls.
- [x] Load each preview independently. Show a loading indicator only in the waiting pane; the ready pane remains playable. Disable Replace original until both previews are ready.
- [x] Format, aspect ratio and Simulate loading controls are mockup-only; omit them in production.

## Queue, history and loading

- [x] Review: no horizontal dividers in the populated queue, retain Select all, bulk actions, file thumbnails, names, before/after sizes, savings, expiry and Review button.
- [x] History: keep current status dropdown, rows, expandable metadata and actions exactly as existing, removing only row dividers.
- [x] Move Compression from standalone settings navigation into Processing immediately after Thumbnails. Preserve deep links and permissions.
- [x] Match loading skeletons to the actual Thumbnails and Compression layouts including Settings, Review and History. Leave other pages unchanged.
