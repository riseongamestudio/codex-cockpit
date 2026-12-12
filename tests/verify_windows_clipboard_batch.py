"""Whole CF_HDROP batches, isolated native API mocks; optional read-only OS proof."""
import base64
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import desktop


def picker():
    value=desktop.NativeFolderPicker('http://127.0.0.1:8765/')
    value._window=SimpleNamespace(get_current_url=lambda:'http://127.0.0.1:8765/')
    return value


def native(paths, *, bad_length=False):
    user, shell=MagicMock(),MagicMock()
    user.OpenClipboard.return_value=True
    user.GetClipboardData.return_value=123
    def query(handle,index,buffer,length):
        assert handle==123
        if index==0xffffffff:return len(paths)
        if bad_length:return 0
        text=str(paths[index])
        if buffer is not None:buffer.value=text
        return len(text)
    shell.DragQueryFileW.side_effect=query
    return user,shell


def read(paths, *, value=None, bad_length=False):
    value=value or picker()
    user,shell=native(paths,bad_length=bad_length)
    with patch.object(desktop.ctypes,'WinDLL',side_effect=[user,shell]):
        try:return value.read_clipboard_files()
        finally:
            user.CloseClipboard.assert_called_once_with()
            assert not value._lock.locked(), 'Failure retained native-operation lock'


def expect_error(paths, text, **options):
    try:read(paths,**options)
    except RuntimeError as error:assert text in str(error),str(error)
    else:raise AssertionError('Partial batch or invalid paths silently accepted')


def live_read(folder):
    folder=folder.resolve(strict=True)
    files=sorted(path for path in folder.iterdir() if path.is_file())
    assert len(files)>=23,'Use at least23 owned fixture files'
    rows=picker().read_clipboard_files()
    assert len(rows)==len(files)
    assert {row['name'] for row in rows}=={path.name for path in files}
    by_name={row['name']:row for row in rows}
    for path in files:
        assert base64.b64decode(by_name[path.name]['data'],validate=True)==path.read_bytes()
    print(json.dumps({'scope':'actual OS CF_HDROP read only; no clipboard write',
                      'status':'PASS','count':len(rows),'fixture_directory':str(folder),
                      'names_sha256':hashlib.sha256('\n'.join(sorted(by_name)).encode()).hexdigest()}))


if len(sys.argv)==3 and sys.argv[1]=='--live-read':
    live_read(Path(sys.argv[2]))
    raise SystemExit(0)

with tempfile.TemporaryDirectory(prefix='cockdex-clipboard-batch-') as directory:
    folder=Path(directory)
    files=[]
    for index in range(23):
        path=folder/f'fixture-{index:02}.txt'
        path.write_bytes(f'owned clipboard fixture {index}'.encode())
        files.append(path)
    for count in (17,23):
        rows=read(files[:count])
        assert len(rows)==count
        assert [row['name'] for row in rows]==[path.name for path in files[:count]]
        assert [base64.b64decode(row['data']) for row in rows]==[path.read_bytes() for path in files[:count]]
    assert read([])==[]
    expect_error(files[:1]+[folder/'missing.txt'],'đang tồn tại')
    expect_error(files[:1]+[folder],'thư mục')
    expect_error(files[:1],'đường dẫn',bad_length=True)
    oversized=folder/'oversized.bin'
    with oversized.open('wb') as out:out.truncate(20*1024*1024+1)
    expect_error([oversized],'20 MiB')
    limit=folder/'at-limit.bin'
    with limit.open('wb') as out:out.truncate(20*1024*1024)
    expect_error([limit,files[0]],'20 MiB')
    # Simulate growth between stat and read. The read is capped at remaining+1.
    original_open=Path.open
    with patch.object(Path,'open',lambda self,*a,**k:io.BytesIO(b'x'*(20*1024*1024+1)) if self==files[0] else original_open(self,*a,**k)):
        expect_error([files[0]],'20 MiB')
    denied=picker()
    denied._window=SimpleNamespace(get_current_url=lambda:'https://foreign.example/')
    with patch.object(desktop.ctypes,'WinDLL',side_effect=AssertionError('Foreign origin accessed clipboard')):
        try:denied.read_clipboard_files()
        except RuntimeError:pass
        else:raise AssertionError('Foreign page received OS clipboard')
print('PASS clipboard batches:17/23 files complete and ordered; invalid/missing/folder/oversize/growth all reject whole batch; native locks/clipboard close; foreign origin denied')
