"""Discovery exports only metadata and has a single event-driven lifecycle."""
import importlib.util
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
from unittest.mock import patch
import uuid

source = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1] / "app" / "discovery.py"
sys.path.insert(0, str(source.parent))
from network import ServerBindings
spec = importlib.util.spec_from_file_location("cockpit_discovery_test", source)
discovery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(discovery)
identity = str(uuid.uuid4())

with tempfile.TemporaryDirectory() as temporary:
    folder = Path(temporary)
    file = folder / "connection-identity.json"
    original = json.dumps({"server_id": identity, "proof_secret": "never-export-this", "extra": "preserve"})
    file.write_text(original, encoding="utf-8")
    assert discovery.stable_server_id(folder) == identity
    assert file.read_text(encoding="utf-8") == original
    # Tailscale Serve may own the raw tailnet socket but route only its DNS Host.
    # An interface that failed binding must not be advertised as a direct origin.
    bound = discovery.connection_info(8765, ['pc.tailabcd.ts.net:8765'], folder,
                                     server_id=identity, addresses=['192.168.0.10'])
    assert bound['origins'] == ['http://192.168.0.10:8765', 'http://pc.tailabcd.ts.net:8765']
    with patch.object(discovery, "get_private_ipv4s", return_value=["192.168.0.10", "100.64.0.12"]):
        info = discovery.connection_info(8765, ["pc.tailabcd.ts.net:8765", "pc.tailabcd.ts.net:443",
                                               "http://pc.tailabcd.ts.net:8080", "https://evil.com",
                                               "https://user:secret@pc.tailabcd.ts.net:443",
                                               "pc.tailabcd.ts.net:443/path"], folder, "PC\x00\nName")
    assert set(info) == {"server_id", "name", "protocol", "origins"}
    assert info["server_id"] == identity and info["name"] == "PCName"
    assert info["origins"] == ["http://192.168.0.10:8765", "http://100.64.0.12:8765",
                               "http://pc.tailabcd.ts.net:8080", "http://pc.tailabcd.ts.net:8765",
                               "https://pc.tailabcd.ts.net"]
    assert "never-export-this" not in json.dumps(info) and "proof_secret" not in json.dumps(info)
    properties = discovery.txt_properties({**info, "proof_secret": "never-export-this"})
    assert properties[b"id"].decode() == identity and properties[b"v"] == b"1"
    assert properties[b"url"] == b"http://192.168.0.10:8765"
    assert json.loads(properties[b"a0"].decode()) == "http://100.64.0.12:8765"
    assert all(len(key) + 1 + len(value) <= 255 for key, value in properties.items())
    assert all(b"secret" not in key + value for key, value in properties.items())
    assert file.read_text(encoding="utf-8") == original
    properties = discovery.txt_properties({**info, "name": "\U0001f642" * 200,
                                            "origins": info["origins"] + ["https://" + "x" * 300] * 20})
    assert all(len(key) + 1 + len(value) <= 255 for key, value in properties.items())
    assert sum(len(key) + 1 + len(value) for key, value in properties.items()) <= 1100

for value in ("10.0.1.2", "172.16.1.2", "192.168.1.2", "100.64.0.27"):
    assert discovery._usable_ipv4(value)
for value in ("8.8.8.8", "127.0.0.1", "0.0.0.0", "169.254.2.3", "100.128.0.1", "::1", None):
    assert not discovery._usable_ipv4(value)

events = []
class FakeResponder:
    def __init__(self, **options):
        events.append(("create", options))
    def register_service(self, info, **options):
        events.append(("register", info))
    def unregister_service(self, info):
        events.append(("unregister", info))
    def close(self):
        events.append(("close",))

module = SimpleNamespace(IPVersion=SimpleNamespace(V4Only="v4"), Zeroconf=FakeResponder,
                         ServiceInfo=lambda *args, **kwargs: {"args": args, **kwargs})
with tempfile.TemporaryDirectory() as folder, patch.dict(sys.modules, {"zeroconf": module}), \
     patch.object(discovery, "_subscribe_address_changes", return_value=None), \
     patch.object(discovery, "get_private_ipv4s", return_value=["192.168.0.10", "100.64.0.27"]):
    changed = []
    advertiser = discovery.DiscoveryAdvertiser(folder, 8765, ["pc.tailabcd.ts.net:8765"], server_id=identity,
                                              on_addresses_changed=lambda: changed.append(threading.current_thread().name))
    advertiser.start()
    assert advertiser.ready.wait(2)
    first_thread = advertiser._thread
    advertiser.start()
    assert advertiser._thread is first_thread
    assert [event[0] for event in events] == ["create", "register"]
    assert events[0][1]["interfaces"] == ["192.168.0.10"], "No Tailscale multicast registration"
    record = events[1][1]
    assert record["args"][0] == "_codexcockpit._tcp.local."
    assert record["addresses"] == [socket.inet_aton("192.168.0.10")]
    advertiser.refresh()
    deadline = time.monotonic() + 2
    while sum(event[0] == "register" for event in events) < 2 and time.monotonic() < deadline:
        threading.Event().wait(.01)
    advertiser.stop()
    advertiser.stop()
    assert not first_thread.is_alive()
    assert [event[0] for event in events] == ["create", "register", "unregister", "close"] * 2
    assert changed == ["cockpit-mdns", "cockpit-mdns"], "Bindings callback belongs to worker, not native callback"
    assert not list(Path(folder).iterdir()), "Passing identity must not write any state"

with tempfile.TemporaryDirectory() as folder, patch.dict(sys.modules, {"zeroconf": module}), \
     patch.object(discovery, "_subscribe_address_changes", return_value=None), \
     patch.object(discovery, "get_private_ipv4s", return_value=[]):
    before = len(events)
    advertiser = discovery.DiscoveryAdvertiser(folder, server_id=identity)
    advertiser.start()
    advertiser.stop()
    assert len(events) == before, "No active LAN must not create a multicast responder"
    assert not advertiser._thread.is_alive()

failed = threading.Event()
attempts = []
class FlakyResponder(FakeResponder):
    def register_service(self, info, **options):
        attempts.append(info)
        if len(attempts) == 1:
            failed.set()
            raise OSError("Interface changed while binding")
        super().register_service(info, **options)

flaky = SimpleNamespace(**{**vars(module), "Zeroconf": FlakyResponder})
with tempfile.TemporaryDirectory() as folder, patch.dict(sys.modules, {"zeroconf": flaky}), \
     patch.object(discovery, "_subscribe_address_changes", return_value=None), \
     patch.object(discovery, "get_private_ipv4s", return_value=["192.168.0.10"]), \
     patch.object(discovery.logging, "exception"):
    advertiser = discovery.DiscoveryAdvertiser(folder, server_id=identity)
    advertiser.start()
    assert failed.wait(2)
    threading.Event().wait(.05)
    assert len(attempts) == 1 and advertiser._thread.is_alive(), "Failure must wait for an event, not spin/retry"
    advertiser.refresh()
    assert advertiser.ready.wait(2), "A later address change must recover without a backend restart"
    assert advertiser.error == ""
    advertiser.stop()
    assert not advertiser._thread.is_alive()

class BoundFixture:
    def __init__(self, address, _):
        if address[0] == '100.64.0.12':
            raise OSError('Existing Serve listener owns this interface')
        self.server_port = address[1]
        self.stop = threading.Event()
    def serve_forever(self): self.stop.wait()
    def shutdown(self): self.stop.set()
    def server_close(self): pass

interfaces = ['192.168.0.10', '100.64.0.12']
bindings = ServerBindings(None, 8765, lambda: interfaces, factory=BoundFixture)
bindings.refresh()
assert bindings.addresses() == ['192.168.0.10']
assert '100.64.0.12' in bindings.errors
interfaces[:] = ['192.168.43.10', '100.64.0.12']
bindings.refresh()
assert bindings.addresses() == ['192.168.43.10'], 'Hotspot changes advertise the new bound interface only'
bindings.close()
assert bindings.addresses() == []

print("PASS discovery identity preservation, metadata allowlist, bound LAN/Serve DNS origins, TXT limits, lifecycle, address-change refresh and event-only failure recovery")
