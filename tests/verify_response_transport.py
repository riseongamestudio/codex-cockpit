"""Verify compressed response framing through a real local HTTP connection."""
from concurrent.futures import ThreadPoolExecutor
import gzip
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import importlib.util
from pathlib import Path
import sys
import threading

root=Path(__file__).resolve().parents[1]/'app'
sys.path.insert(0,str(root))
spec=importlib.util.spec_from_file_location('transport_test',root/'server.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
body=('Thông tin hội thoại và kết quả công cụ. '*8000).encode()
class Handler(m.Handler):
    def do_GET(self):
        self.send_body(200,body,'application/json; charset=utf-8')

server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
worker=threading.Thread(target=server.serve_forever,daemon=True);worker.start()
def read(route,accept):
    c=HTTPConnection('127.0.0.1',server.server_port,timeout=5)
    try:
        c.request('GET',route,headers={'Accept-Encoding':accept})
        r=c.getresponse();data=r.read()
        assert len(data)==int(r.getheader('Content-Length'))
        compressed=r.getheader('Content-Encoding')=='gzip'
        assert (gzip.decompress(data) if compressed else data)==body
        return compressed,len(data),r.getheader('Vary')
    finally:c.close()
try:
    encoded,size,vary=read('/api/session','gzip, deflate')
    assert encoded and size<len(body)//10 and 'Accept-Encoding' in vary
    assert not read('/api/session','gzip;q=0')[0]
    assert not read('/api/session','gzip; q=0.00')[0]
    assert read('/api/session','gzip;q=0.5')[0]
    assert not read('/api/session','identity')[0]
    assert not read('/api/control/status','gzip')[0], 'No authentication data compression'
    assert not read('/api/control/login','gzip')[0]
    c=HTTPConnection('127.0.0.1',server.server_port,timeout=5)
    c.request('GET','/',headers={'Accept-Encoding':'gzip'})
    first=c.getresponse();assert gzip.decompress(first.read())==body
    transport=c.sock
    assert transport is not None and first.version==11
    c.request('GET','/api/session',headers={'Accept-Encoding':'gzip'})
    second=c.getresponse();assert gzip.decompress(second.read())==body
    assert c.sock is transport, 'GET responses reuse their existing framed socket'
    c.close()
    with ThreadPoolExecutor(max_workers=4) as pool:
        results=list(pool.map(lambda _:read('/','gzip'),range(12)))
    assert all(row[0] for row in results)
finally:
    server.shutdown();server.server_close();worker.join()
print('PASS HTTP transport: exact compressed lengths, UTF-8 roundtrip, negotiation, auth exclusion, concurrent reads')
