"""Static security/lifecycle contracts; no ADB, device, backend or camera launch."""
from pathlib import Path
import re

ROOT=Path(__file__).resolve().parents[1]
JAVA=ROOT/'android/app/src/main/java/com/riseon/cockdex'
main=(JAVA/'MainActivity.java').read_text(encoding='utf-8')
gallery=(JAVA/'InlineImageGallery.java').read_text(encoding='utf-8')
provider=(JAVA/'CaptureProvider.java').read_text(encoding='utf-8')
fixture=(ROOT/'android/app/src/androidTest/java/com/riseon/cockdex/NativeAttachmentsFixture.java').read_text(encoding='utf-8')

def block(source, marker):
    start=source.index('{',source.index(marker));depth=1;end=start+1
    while depth:
        depth += (source[end]=='{')-(source[end]=='}');end+=1
    return source[start:end]

capture=block(main,'private void startImageCapture()')
result=block(main,'if(requestCode>=REQUEST_CAPTURE_BASE')
for binding in ('pendingCaptureCallback=imageCallback','pendingCaptureWeb=web','pendingCaptureNavigation=navigationGeneration'):
    assert binding in capture,binding
for guard in ('requestCode!=pendingCaptureRequest','imageCallback==captureCallback','web==captureWeb','navigationGeneration==captureNavigation'):
    assert guard in result,guard
assert result.index('clearPendingCapture()')<result.index('boolean accepted=false')
assert 'releaseCapture(captured,!accepted)' in result
cancel=block(main,'private void cancelPendingCapture()')
assert 'clearPendingCapture()' in cancel and 'releaseCapture(uri,true)' in cancel
assert 'cancelPendingCapture()' in block(main,'private void cancelImagePicker()')
for marker in ('void onPageStarted','void doUpdateVisitedHistory','boolean onRenderProcessGone','private void showSetup','void onDestroy'):
    assert 'cancelImagePicker()' in block(main,marker),marker
assert 'cancelPendingCapture()' in block(main,'imageGallery.show(')
assert 'cancelPendingCapture()' not in block(main,'void onPause()')
assert 'cancelImagePicker()' not in block(main,'void onPause()'), 'Camera pause must preserve exact pending result'
assert 'FLAG_GRANT_READ_URI_PERMISSION|Intent.FLAG_GRANT_WRITE_URI_PERMISSION' in block(main,'private void releaseCapture')
assert 'MODE_READ_WRITE|ParcelFileDescriptor.MODE_TRUNCATE' in provider and '"rwt".equals(mode)' in provider
assert 'MODE_CREATE' not in provider, 'Provider must not create an unbound path from open mode'
assert 'getCanonicalFile().getParentFile().equals(directory)' in provider
assert 'photo.mark.setVisibility(View.VISIBLE)' in block(gallery,'void addCaptured')
assert 'photo.cell.setSelected(true)' in block(gallery,'void addCaptured')
assert 'getChildAt(1)' in fixture
assert 'originalImages<4' not in fixture
assert gallery.index('addCameraCell(); // Camera capture') < gallery.index('if(hasAccess())refresh();else requestAccess();')
assert not re.search(r'photos\.size\(\)\s*<\s*200',gallery)
page=block(gallery,'private void loadNextPage')
assert 'PAGE_SIZE+1' in page and 'page.size()==PAGE_SIZE' in page
assert '" < ? OR ("+date+" = ? AND "+id+" < ?))"' in page
assert '" DESC, "+id+" DESC"' in page
assert 'knownPhotos.add(uri)' in page
assert 'metadataIo.getQueue().clear()' in block(gallery,'private void closeWithReason')
assert 'metadataIo.shutdownNow()' in block(gallery,'void destroy()')
assert 'RejectedExecutionException' in page
print('PASS static Android capture contracts: exact callback/WebView/navigation/request identity, cancel/revoke/delete lifecycle, camera pause preserved, safe rwt/provider confinement, selected capture mark, correct fixture photo, paged metadata without total-count cap')
