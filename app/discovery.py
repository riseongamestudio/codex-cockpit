"""Event-driven LAN discovery metadata; discovery never authorizes a client."""
import ctypes
import ipaddress
import json
import logging
import os
from pathlib import Path
import re
import socket
import threading
from urllib.parse import urlsplit
import uuid
from app_paths import app_data

SERVICE_TYPE = "_codexcockpit._tcp.local."
PROTOCOL_VERSION = 1
_PRIVATE = tuple(ipaddress.ip_network(value) for value in
                 ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10"))
_TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
_VIRTUAL = re.compile(r"virtual|hyper-v|vethernet|vmware|vbox|virtualbox|wsl|docker|loopback", re.I)


def _usable_ipv4(value):
    try:
        address = ipaddress.IPv4Address(value)
        return any(address in network for network in _PRIVATE)
    except (ValueError, TypeError):
        return False


def _windows_adapters():
    """Read operational IPv4 interfaces using IP Helper, without a subprocess."""
    class SocketAddress(ctypes.Structure):
        _fields_ = [("pointer", ctypes.c_void_p), ("length", ctypes.c_int)]
    class Unicast(ctypes.Structure):
        pass
    Unicast._fields_ = [("alignment", ctypes.c_uint64), ("next", ctypes.POINTER(Unicast)),
                       ("address", SocketAddress)]
    class Adapter(ctypes.Structure):
        pass
    Adapter._fields_ = [
        ("alignment", ctypes.c_uint64), ("next", ctypes.POINTER(Adapter)),
        ("adapter_name", ctypes.c_char_p), ("unicast", ctypes.POINTER(Unicast)),
        ("anycast", ctypes.c_void_p), ("multicast", ctypes.c_void_p), ("dns", ctypes.c_void_p),
        ("dns_suffix", ctypes.c_wchar_p), ("description", ctypes.c_wchar_p), ("name", ctypes.c_wchar_p),
        ("physical", ctypes.c_ubyte * 8), ("physical_length", ctypes.c_uint32),
        ("flags", ctypes.c_uint32), ("mtu", ctypes.c_uint32),
        ("interface_type", ctypes.c_uint32), ("status", ctypes.c_int),
    ]
    api = ctypes.WinDLL("iphlpapi", use_last_error=True).GetAdaptersAddresses
    api.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                    ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    api.restype = ctypes.c_uint32
    size = ctypes.c_uint32(16384)
    for _ in range(3):
        buffer = ctypes.create_string_buffer(size.value)
        result = api(socket.AF_INET, 2 | 4 | 8, None, buffer, ctypes.byref(size))
        if result == 111:  # ERROR_BUFFER_OVERFLOW: interface inventory changed.
            continue
        if result in (232, 2):
            return []
        if result:
            raise OSError(result, "GetAdaptersAddresses failed")
        rows = []
        adapter = ctypes.cast(buffer, ctypes.POINTER(Adapter))
        while adapter:
            item = adapter.contents
            label = (item.name or "") + " " + (item.description or "")
            tailscale = "tailscale" in label.lower()
            if item.status == 1 and ((item.interface_type in (6, 71) and not _VIRTUAL.search(label)) or tailscale):
                address = item.unicast
                while address:
                    entry = address.contents.address
                    if entry.pointer and entry.length >= 8:
                        family = ctypes.c_ushort.from_address(entry.pointer).value
                        if family == socket.AF_INET:
                            rows.append(socket.inet_ntoa(ctypes.string_at(entry.pointer + 4, 4)))
                    address = address.contents.next
            adapter = item.next
        return rows
    raise OSError("Adapter inventory changed repeatedly")


def get_private_ipv4s():
    """Active physical LAN addresses plus an active Tailscale address; public IPs excluded."""
    try:
        if os.name == "nt":
            rows = _windows_adapters()
        else:
            import ifaddr
            rows = [ip.ip for adapter in ifaddr.get_adapters() if not _VIRTUAL.search(adapter.nice_name)
                    for ip in adapter.ips if isinstance(ip.ip, str)]
        return sorted({value for value in rows if _usable_ipv4(value)},
                      key=lambda value: (ipaddress.IPv4Address(value) in _TAILSCALE,
                                         int(ipaddress.IPv4Address(value))))
    except OSError:
        logging.exception("Could not enumerate local discovery addresses")
        return []


def _subscribe_address_changes(callback):
    """Native notifications wake the publisher only when an IPv4 address changes."""
    if os.name != "nt":
        return None
    library = ctypes.WinDLL("iphlpapi", use_last_error=True)
    callback_type = ctypes.WINFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int)
    native_callback = callback_type(lambda _context, _row, _kind: callback())
    subscribe = library.NotifyUnicastIpAddressChange
    subscribe.argtypes = [ctypes.c_ushort, callback_type, ctypes.c_void_p,
                          ctypes.c_ubyte, ctypes.POINTER(ctypes.c_void_p)]
    subscribe.restype = ctypes.c_uint32
    cancel = library.CancelMibChangeNotify2
    cancel.argtypes = [ctypes.c_void_p]
    cancel.restype = ctypes.c_uint32
    handle = ctypes.c_void_p()
    result = subscribe(socket.AF_INET, native_callback, None, False, ctypes.byref(handle))
    if result:
        logging.warning("LAN address change notifications unavailable: %s", result)
        return None
    # Keep the callback and DLL alive for the lifetime of the OS registration.
    return library, handle, native_callback


def _unsubscribe_address_changes(subscription):
    if subscription:
        library, handle, _callback = subscription
        library.CancelMibChangeNotify2(handle)


def stable_server_id(folder):
    """Read the backend's canonical identity; never create or rewrite its secret file."""
    value = json.loads((Path(folder) / "connection-identity.json").read_text(encoding="utf-8"))
    return str(uuid.UUID(value.get("server_id") or value.get("id")))


def _proxy_origin(value):
    if not isinstance(value, str) or len(value) > 300:
        return None
    try:
        default_scheme = "http://" if value.rsplit(":", 1)[-1] in ("80", "8765") else "https://"
        parsed = urlsplit(value if "://" in value else default_scheme + value)
        if parsed.scheme not in ("http", "https") or parsed.username or parsed.password:
            return None
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            return None
        host = parsed.hostname or ""
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,240})\.ts\.net", host):
            return None
        port = parsed.port
        if port is not None and not 1 <= port <= 65535:
            return None
        suffix = "" if port is None or (parsed.scheme, port) in (("https", 443), ("http", 80)) else ":" + str(port)
        return parsed.scheme + "://" + host + suffix
    except ValueError:
        return None


def connection_info(port=8765, proxy_hosts=(), folder=None, name=None, server_id=None, addresses=None):
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("Invalid backend port")
    folder = folder or app_data()
    label = str(name if name is not None else socket.gethostname())
    label = "".join(character for character in label if character.isprintable())[:64] or "Cockdex"
    origins = ["http://" + address + ":" + str(port) for address in
               (get_private_ipv4s() if addresses is None else addresses) if _usable_ipv4(address)]
    origins += sorted({origin for value in proxy_hosts if (origin := _proxy_origin(value))})
    return {"server_id": str(uuid.UUID(server_id)) if server_id else stable_server_id(folder), "name": label, "protocol": PROTOCOL_VERSION,
            "origins": list(dict.fromkeys(origins))}


def txt_properties(info):
    """TXT aN values are JSON strings, not cookies, passwords, or trust assertions."""
    origins = info.get("origins", [])
    primary = next((origin for origin in origins if origin.startswith("http://") and
                    _usable_ipv4(urlsplit(origin).hostname) and
                    ipaddress.IPv4Address(urlsplit(origin).hostname) not in _TAILSCALE), "")
    properties = {"v": str(PROTOCOL_VERSION), "id": str(uuid.UUID(info["server_id"])),
                  "name": info["name"].encode("utf-8")[:120].decode("utf-8", errors="ignore"), "url": primary}
    aliases = [origin for origin in origins if origin != primary]
    total = sum(len(key.encode()) + 1 + len(value.encode()) for key, value in properties.items())
    for origin in aliases[:8]:
        value = json.dumps(origin, ensure_ascii=True, separators=(",", ":"))
        key = "a" + str(sum(key.startswith("a") and key[1:].isdigit() for key in properties))
        length = len(key.encode()) + 1 + len(value.encode())
        if length <= 255 and total + length <= 1100:
            properties[key] = value
            total += length
    return {key.encode("ascii"): value.encode("utf-8") for key, value in properties.items()}


class DiscoveryAdvertiser:
    """One mDNS responder lifecycle; no periodic scans, shell commands, or browser work."""
    def __init__(self, folder, port=8765, proxy_hosts=(), name=None, server_id=None, on_addresses_changed=None, address_provider=None):
        self.folder, self.port, self.proxy_hosts, self.name = folder, port, tuple(proxy_hosts), name
        self.server_id = server_id
        self.address_provider = address_provider
        self.on_addresses_changed = on_addresses_changed
        self.error = ""
        self._stop = threading.Event()
        self._refresh = threading.Event()
        self._lock = threading.Lock()
        self._thread = None
        self.ready = threading.Event()

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._refresh.clear()
            self.ready.clear()
            self.error = ""
            self._thread = threading.Thread(target=self._run, daemon=True, name="cockpit-mdns")
            self._thread.start()

    def _run(self):
        subscription = None
        try:
            from zeroconf import IPVersion, ServiceInfo, Zeroconf
            subscription = _subscribe_address_changes(self.refresh)
            while not self._stop.is_set():
                responder = service = None
                try:
                    if self.on_addresses_changed:
                        self.on_addresses_changed()
                    info = connection_info(self.port, self.proxy_hosts, self.folder, self.name, self.server_id,
                                           addresses=self.address_provider() if self.address_provider else None)
                    addresses = [urlsplit(origin).hostname for origin in info["origins"]
                                 if origin.startswith("http://") and _usable_ipv4(urlsplit(origin).hostname)
                                 and ipaddress.IPv4Address(urlsplit(origin).hostname) not in _TAILSCALE]
                    if addresses:
                        label = re.sub(r"[^a-zA-Z0-9_-]", "-", info["name"])[:30]
                        service = ServiceInfo(SERVICE_TYPE, "Cockdex " + label + "-" + info["server_id"][:8] + "." + SERVICE_TYPE,
                                              addresses=[socket.inet_aton(value) for value in addresses], port=self.port,
                                              properties=txt_properties(info), server="cockpit-" + info["server_id"] + ".local.")
                        responder = Zeroconf(interfaces=addresses, ip_version=IPVersion.V4Only)
                        responder.register_service(service, allow_name_change=True)
                        self.error = ""
                        self.ready.set()
                    self._refresh.wait()
                except Exception:
                    self.error = "LAN discovery is unavailable; saved connections still work."
                    logging.exception("Could not advertise Cockdex on the current LAN")
                    # A native address-change event or explicit refresh retries; never poll.
                    self._refresh.wait()
                finally:
                    if responder:
                        try:
                            if service:
                                responder.unregister_service(service)
                        except Exception:
                            logging.exception("Could not withdraw the old LAN discovery record")
                        finally:
                            responder.close()
                    self.ready.clear()
                if self._stop.wait(.25):
                    break
                self._refresh.clear()
        except Exception:
            self.error = "LAN discovery is unavailable; saved connections still work."
            logging.exception("Could not advertise Cockdex on the LAN")
        finally:
            _unsubscribe_address_changes(subscription)

    def refresh(self):
        self._refresh.set()

    def stop(self):
        self._stop.set()
        self._refresh.set()
        thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout=5)

    close = stop
