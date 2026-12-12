"""Bind local interfaces individually so an existing tailnet proxy can coexist."""
import threading
from http.server import ThreadingHTTPServer


class ServerBindings:
    def __init__(self, handler, port, address_provider, factory=ThreadingHTTPServer):
        self.handler, self.port, self.address_provider, self.factory = handler, port, address_provider, factory
        self.primary = factory(('127.0.0.1', port), handler)
        self.port = self.primary.server_port
        self.extra, self.errors = {}, {}
        self.lock = threading.RLock()
        self.closed = False

    def addresses(self):
        """Advertise only interfaces actually owned by this backend."""
        with self.lock:
            return sorted(self.extra)

    def refresh(self):
        addresses = set(self.address_provider()) - {'127.0.0.1', '0.0.0.0'}
        removed = []
        with self.lock:
            if self.closed:
                return
            for address in set(self.extra) - addresses:
                removed.append(self.extra.pop(address))
            for address in addresses - set(self.extra):
                try:
                    server = self.factory((address, self.port), self.handler)
                except OSError as error:
                    # A Tailscale Serve listener may already own the tailnet IP.
                    self.errors[address] = str(error)
                    continue
                self.errors.pop(address, None)
                worker = threading.Thread(target=server.serve_forever, daemon=True, name='cockpit-http-' + address)
                self.extra[address] = (server, worker)
                worker.start()
        for server, worker in removed:
            server.shutdown()
            server.server_close()
            worker.join(timeout=2)

    def close(self):
        with self.lock:
            self.closed = True
            remaining, self.extra = list(self.extra.values()), {}
        for server, worker in remaining:
            server.shutdown()
            server.server_close()
            worker.join(timeout=2)
