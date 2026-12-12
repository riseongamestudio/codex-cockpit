# Android camera source checkpoint

The capture result belongs to the exact pending WebView file callback, WebView
object, page URL, navigation generation and request code. A stale activity result
cannot consume a replacement capture. The result clears the pending binding
before inspection, always revokes temporary grants, and deletes rejected output.

Picker cancellation, replacement, document/history navigation, setup, renderer
loss and Activity destruction revoke/delete pending output. Ordinary camera
`onPause` preserves the binding so the camera result can return to the same
gallery. A captured photo enters the existing selection with its visible check
mark. `CaptureProvider` supports `rwt` only as read/write plus truncation of an
already created, UUID-named private capture; it never creates arbitrary paths.

Gallery metadata now loads 60 rows per request using descending DATE_ADDED/_ID
keyset pagination. One bounded metadata worker and a generation-bound cancellation
signal keep each request finite. Scrolling near the loaded bottom requests the
next page; no 200-photo library cutoff or selection-count limit remains.
Thumbnails still load only near the viewport, and stale work is cancelled on
close. Metadata/cell objects accumulate only for pages actually browsed; this is
not a claim of full RecyclerView virtualization for arbitrarily large libraries.

`tests/verify_android_capture_contract.py` checks static lifecycle/security
invariants. Debug application and AndroidTest Java compile pass. No ADB, device,
real camera, app installation, release build or backend operation was performed
for this source checkpoint. Actual external-camera pause/result behavior and
scrolling beyond 200 photos still require runtime QA before claiming completion.
