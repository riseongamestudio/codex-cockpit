"""Package the signed Android release beside the PC app for local updates."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import zipfile

EXPECTED_PACKAGE = 'com.riseon.cockdex'
EXPECTED_CERT = '7da537215de5e2af1bfbaa0f91708fd3baa464dc832af17fba90368e5ff2d2a5'


def stage_android_update(root):
    root = Path(root)
    artifact = root / 'android/app/build/outputs/apk/release/app-release.apk'
    sdk = Path(os.environ.get('ANDROID_SDK_ROOT') or os.environ.get('ANDROID_HOME')
               or Path(os.environ['LOCALAPPDATA']) / 'Android/Sdk')
    builds = sorted((sdk / 'build-tools').glob('*/aapt2.exe'), reverse=True)
    assert builds, 'Android SDK build-tools are required to verify the release APK'
    aapt = builds[0]
    signer = aapt.parent / 'lib/apksigner.jar'
    java_home = Path(os.environ.get('JAVA_HOME') or r'C:\Program Files\Android\Android Studio\jbr')
    java = java_home / 'bin/java.exe'
    assert artifact.is_file() and java.is_file() and signer.is_file(), 'Build the signed release APK before packaging Windows'
    verify = subprocess.run([str(java), '-jar', str(signer), 'verify', '--print-certs', str(artifact)],
                            check=True, capture_output=True, text=True, timeout=30)
    certificate = re.search(r'certificate SHA-256 digest:\s*([0-9a-fA-F]{64})', verify.stdout)
    assert certificate and certificate[1].lower() == EXPECTED_CERT, 'APK must retain the installed Cockdex release signing certificate'
    badging = subprocess.run([str(aapt), 'dump', 'badging', str(artifact)],
                             check=True, capture_output=True, text=True, encoding='utf-8', timeout=30).stdout
    package = re.search(r"^package: name='([^']+)' versionCode='([0-9]+)' versionName='([^']+)'", badging, re.M)
    assert package and package[1] == EXPECTED_PACKAGE, 'Unexpected Android package'
    assert 'application-debuggable' not in badging, 'Never distribute a debug APK as a phone update'
    gradle = (root / 'android/app/build.gradle').read_text(encoding='utf-8')
    declared_version = re.search(r"\bversionName\s+['\"]([^'\"]+)", gradle)
    assert declared_version and package[3] == declared_version[1], 'APK versionName is stale for the Android source'
    # Windows and Android publish independently. Keep the actual signed APK's
    # version; a PC-only release must never label an unchanged APK as newer.
    assert int(package[2]) == int(re.search(r'\bversionCode\s+(\d+)', gradle)[1]), 'APK versionCode is stale'
    assert artifact.stat().st_size <= 64 * 1024 * 1024, 'APK exceeds local update size limit'
    with zipfile.ZipFile(artifact) as archive:
        assert not any(name.lower().endswith(('.jks', '.keystore', 'signing.properties')) for name in archive.namelist()), 'Signing material must not be included in the APK'
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    folder = root / 'build/generated/android-update'
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / 'Cockdex-android.apk'
    if not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest() != digest:
        shutil.copyfile(artifact, target)
    manifest = {'version': package[3], 'version_code': int(package[2]),
                'sha256': digest, 'size': target.stat().st_size}
    (folder / 'android-update.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    return folder, {**manifest, 'package': package[1], 'certificate_sha256': certificate[1].lower(),
                    'release_signature_verified': True, 'debuggable': False}


if __name__ == '__main__':
    folder, report = stage_android_update(Path(__file__).resolve().parents[1])
    print(json.dumps(report))
