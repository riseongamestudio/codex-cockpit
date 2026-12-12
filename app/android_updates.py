"""Read-only distribution of one packaged, hash-verified Android release.

Packaging verifies the signer/package/version before producing this manifest.
Runtime only trusts the fixed bundled paths and verifies bytes against it; it
does not run tools, fetch releases, use credentials, or install anything.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import threading
import zipfile

from updates import version

APK_NAME = 'Cockdex-android.apk'
DOWNLOAD_PATH = '/download/' + APK_NAME
MAX_APK_BYTES = 64 * 1024 * 1024
MAX_MANIFEST_BYTES = 16 * 1024
UNAVAILABLE = 'Chưa có bản Android đã xác minh để tải.'


class AndroidUpdateUnavailable(Exception):
    pass


def _identity(value):
    return (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns)


class AndroidUpdates:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.folder = self.root / 'android'
        self.apk = self.folder / APK_NAME
        self.manifest = self.folder / 'android-update.json'
        self.lock = threading.Lock()
        self.cached_key = None
        self.cached_metadata = None

    def _files(self):
        if self.folder.is_symlink() or self.folder.resolve() != self.folder:
            raise AndroidUpdateUnavailable(UNAVAILABLE)
        identities = []
        for path, limit in ((self.manifest, MAX_MANIFEST_BYTES), (self.apk, MAX_APK_BYTES)):
            if path.is_symlink() or path.resolve() != path:
                raise AndroidUpdateUnavailable(UNAVAILABLE)
            info = path.stat()
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
                raise AndroidUpdateUnavailable(UNAVAILABLE)
            identities.append(_identity(info))
        return tuple(identities)

    def _verify(self):
        key = self._files()
        if key == self.cached_key and self.cached_metadata is not None:
            return dict(self.cached_metadata)
        self.cached_key = self.cached_metadata = None
        with self.manifest.open('rb') as source:
            raw_manifest = source.read(MAX_MANIFEST_BYTES + 1)
            if len(raw_manifest) > MAX_MANIFEST_BYTES or _identity(os.fstat(source.fileno())) != key[0]:
                raise AndroidUpdateUnavailable(UNAVAILABLE)
        document = json.loads(raw_manifest.decode('utf-8'))
        if (not isinstance(document, dict) or set(document) != {'version', 'version_code', 'sha256', 'size'}
                or not isinstance(document['version'], str) or document['version'].startswith('v') or version(document['version']) is None
                or type(document['version_code']) is not int or not 1 <= document['version_code'] <= 2100000000
                or type(document['size']) is not int or not 0 < document['size'] <= MAX_APK_BYTES
                or not isinstance(document['sha256'], str) or re.fullmatch('[0-9a-f]{64}', document['sha256']) is None
                or document['size'] != key[1][2]):
            raise AndroidUpdateUnavailable(UNAVAILABLE)
        with self.apk.open('rb') as source:
            if _identity(os.fstat(source.fileno())) != key[1] or source.read(4) != b'PK\x03\x04':
                raise AndroidUpdateUnavailable(UNAVAILABLE)
            source.seek(0)
            digest, total = hashlib.sha256(), 0
            while total <= document['size']:
                chunk = source.read(min(64 * 1024, document['size'] + 1 - total))
                if not chunk:
                    break
                digest.update(chunk)
                total += len(chunk)
            if total != document['size'] or digest.hexdigest() != document['sha256']:
                raise AndroidUpdateUnavailable(UNAVAILABLE)
            source.seek(0)
            with zipfile.ZipFile(source) as archive:
                # Only inspect the central directory, never extract or decompress
                # attacker-selected entries. APKs require a root AndroidManifest.
                try:
                    manifest_entry = archive.getinfo('AndroidManifest.xml')
                except KeyError:
                    raise AndroidUpdateUnavailable(UNAVAILABLE) from None
                if manifest_entry.is_dir():
                    raise AndroidUpdateUnavailable(UNAVAILABLE)
        if self._files() != key:
            raise AndroidUpdateUnavailable(UNAVAILABLE)
        self.cached_key = key
        self.cached_metadata = {'available': True, **document, 'download_path': DOWNLOAD_PATH}
        return dict(self.cached_metadata)

    def metadata(self):
        with self.lock:
            try:
                return self._verify()
            except (AndroidUpdateUnavailable, OSError, ValueError, TypeError, zipfile.BadZipFile):
                self.cached_key = self.cached_metadata = None
                return {'available': False, 'error': UNAVAILABLE}

    def open_artifact(self):
        """Return metadata and an already opened verified file; caller closes it."""
        with self.lock:
            source = None
            try:
                metadata = self._verify()
                source = self.apk.open('rb')
                if (self._files() != self.cached_key
                        or _identity(os.fstat(source.fileno())) != self.cached_key[1]):
                    raise AndroidUpdateUnavailable(UNAVAILABLE)
                return metadata, source
            except (AndroidUpdateUnavailable, OSError, ValueError, TypeError, zipfile.BadZipFile):
                if source is not None:
                    source.close()
                self.cached_key = self.cached_metadata = None
                raise AndroidUpdateUnavailable(UNAVAILABLE) from None
