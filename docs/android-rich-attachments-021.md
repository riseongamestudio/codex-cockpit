# Android rich attachment implementation candidate

Native source targets Android8/API26 and newer. It advertises
`CockdexRichAttachments/1` and `CockdexInlinePhotos/1` independently from the
legacy native file chooser marker. A new APK is required; serving new PC
JavaScript does not add these native features to Android020.

## Clipboard and keyboard images

`ClipboardWebView` preserves the ordinary WebView input connection, advertises
PNG/JPEG/WebP/GIF to the IME, and accepts `commitContent` content URIs. It
requests/relinquishes the OS read grant when the IME supplies that flag.
Explicit native edit-menu Paste and Ctrl+V can read an image URI from the
clipboard. There is no clipboard listener, background clipboard read, exported
provider, or JavaScript interface. A missing native Paste action is added only
when the user opens an edit menu and the clipboard description contains an
image. Plain-text paste delegates to WebView.

`NativeImagePaste` sends data outward only into the focused composer using the
typed `window.CockdexNativeAttachments` nonce protocol. The receiver owns the
selected-thread binding. Native checks the current WebView, paired origin,
foreground activity, setup state and focus before every asynchronous step.
Navigation/pause/destroy cancels pending transfer and releases grants. A
pending nonce cancellation is flushed on a valid resume; it cannot read files.

Only `content://` image streams from the actual gesture are opened. The
resolver MIME and PNG/JPEG/WebP/GIF signature must agree. Limits are four
images,20MiB total,15 seconds, and48KiB raw per sequential chunk (64KiB
base64). Names are sanitized; no URI is sent to JavaScript. The existing image
compression/draft/send pipeline receives the constructed browser `File`s.
No code sends a chat automatically.

Protocol methods are `preparePaste`, `beginPaste`, `appendPaste`, `finishPaste`,
and `cancelPaste`; every response is boolean. Native holds an exact UUID nonce
for one operation. Timed-out, background, stale-origin and rejected receiver
operations stop without retrying or changing the selected conversation.

Android documents the platform interaction and URI grant lifecycle in
[Image keyboard support](https://developer.android.com/develop/ui/views/touch-and-input/image-keyboard).

## Inline photo tray

An image-only WebView file chooser opens a native bottom gallery inside the
same activity and hides the IME. The panel uses the remembered keyboard height
and resizes the page above it. Its cells return selected content URIs through
the original `ValueCallback<Uri[]>`; the ordinary file-input onchange pipeline
continues unchanged. Arbitrary-file selection still uses DocumentsUI.

The panel queries at most200 images, loads bounded thumbnails off the UI
thread, and cancels stale queries/queued thumbnail jobs on close or refresh.
Only the user's image-button/reselection action requests media access:
`READ_MEDIA_IMAGES` on API33+, selected-photo access on API34+, and
`READ_EXTERNAL_STORAGE` scoped to API32 and older. The panel handles denied,
partial and empty access without replacing pairing or opening another app.
No permission is requested to paste an already granted clipboard/IME URI.

Hardware Back closes the tray first. Touching the WebView dismisses it before
normal page handling, allowing the user to return to the keyboard; touching a
native gallery cell does not trigger the WebView listener. Selection callbacks
check the original page URL/hash as well as native navigation/origin before
giving the file input any URI.

Photo-access behavior follows
[Selected Photos Access](https://developer.android.com/about/versions/14/changes/partial-photo-video-access).

## Verification boundary

The focused Android fixture uses an owned96×96 PNG inserted into emulator5558's
MediaStore. It exercises the real input connection and OS clipboard, reads the
actual composer through Android `WebView.evaluateJavascript`, observes actual
native screenshots, and never sends messages. Host input uses documented ADB
native keys/taps/long press, without attaching DevTools. The fixture deletes
its own image and previews; the host restores any photos permission it granted.

Actual verified at the time of this candidate:

- `InputConnection.commitContent` produces one image preview; flags0 on an
  app-owned URI was tested. A third-party IME read-grant lifecycle is reviewed
  in source, not yet measured with a separate actual IME.
- Native Ctrl+V on an OS image clipboard produces one preview.
- Actual Android long press shows Paste; tapping that native menu produces one
  preview. Plain-text behavior remains delegated to the standard input.
- Gallery native tap/selection, Back and return-to-keyboard remain runtime gates
  until the final report marks them as passed. Do not infer them from a direct
  Java or JavaScript handler invocation.

Runtime evidence is in `work/android-native-attachments-report.json`. Debug
builds remain internal QA until the release owner bumps/signs/publishes. This
document does not claim an OPPO update or physical-device verification.
