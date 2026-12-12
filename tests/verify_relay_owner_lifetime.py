"""Isolated lifetime/registry tests; never inspect or signal a live Desktop."""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import desktop_relay as relay


def record(pid, created, *, desktop=False, path='fixture/ChatGPT.exe', state=True):
    closed = []
    owner = relay.DesktopLifetimeOwner(pid, created, path, lambda: state, lambda: closed.append(True))
    owner.desktop_verified = desktop
    owner.closed = closed
    return owner


def ancestry():
    # Actual shape: frozen runtime -> bootloader -> packaged utility -> main
    # Desktop -> shell. Utility exit must not be used as the owner's lifetime.
    records = {5: record(5, 50), 4: record(4, 40),
               3: record(3, 30, desktop=True), 2: record(2, 20, desktop=True),
               1: record(1, 10, path='fixture/shell.exe')}
    got = relay._desktop_ancestor({5: 4, 4: 3, 3: 2, 2: 1}, 5, records.get)
    assert got is records[2], 'Packaged utility was mistaken for Desktop main'
    assert all(r.closed for pid, r in records.items() if pid != 2)
    assert not got.closed
    got.close(); got.close()
    assert len(got.closed) == 1
    reused = {5: record(5, 50), 4: record(4, 60, desktop=True)}
    assert relay._desktop_ancestor({5: 4}, 5, reused.get) is None
    assert all(r.closed for r in reused.values()), 'Reused parent handles leaked'
    unknown = {5: record(5, 50), 4: record(4, 40, desktop=True)}
    assert relay._desktop_ancestor({5: 4, 4: 3}, 5, unknown.get) is None
    assert all(r.closed for r in unknown.values()), 'Unverified ancestry selected utility'
    transient = {5: record(5, 50), 4: record(4, 40, desktop=True)}
    def failed_metadata(pid):
        if pid == 3:
            raise OSError('isolated metadata failure')
        return transient.get(pid)
    assert relay._desktop_ancestor({5: 4, 4: 3}, 5, failed_metadata) is None
    assert all(r.closed for r in transient.values())
    unverified_main = {5: record(5, 50), 4: record(4, 40, desktop=True), 3: record(3, 30)}
    assert relay._desktop_ancestor({5: 4, 4: 3}, 5, unverified_main.get) is None
    assert all(r.closed for r in unverified_main.values())
    cycle = {5: record(5, 50), 4: record(4, 40, desktop=True)}
    assert relay._desktop_ancestor({5: 4, 4: 5}, 5, cycle.get) is None
    assert all(r.closed for r in cycle.values())


class Child:
    def __init__(self, stubborn=False):
        self.stdin = io.BytesIO()
        self.terminated = 0
        self.waits = 0
        self.stubborn = stubborn
        self.done = False

    def poll(self):
        return 0 if self.done else None

    def wait(self, timeout=None):
        self.waits += 1
        if self.stubborn:
            raise subprocess.TimeoutExpired('owned-fixture-only', timeout)
        assert self.stdin.closed
        self.done = True
        return 0

    def terminate(self):
        self.terminated += 1
        self.done = True


def lifetime():
    for state in (True, None):
        child, owner, stop = Child(), record(11, 123, state=state), threading.Event()
        thread = threading.Thread(target=relay.monitor_desktop_owner,
                                  args=(owner, child, stop), kwargs={'interval': .005})
        thread.start(); time.sleep(.025); stop.set(); thread.join(1)
        assert not thread.is_alive() and owner.closed
        assert not child.stdin.closed and child.terminated == child.waits == 0
    for stubborn in (False, True):
        child, owner = Child(stubborn), record(11, 123, state=False)
        exited = []
        relay.monitor_desktop_owner(owner, child, threading.Event(), interval=.001,
                                    grace=.01, exited=lambda: exited.append(True))
        assert child.stdin.closed and child.waits == 1 and owner.closed and exited
        assert child.terminated == int(stubborn)
    # Same numeric PID now names another process, but retained-creation probe
    # still reports the old object's death. No API opens or signals that PID.
    owner = record(11, 123, state=False)
    child = Child(stubborn=True)
    with patch.object(relay, 'process_alive', side_effect=AssertionError('PID-only lifetime probe')):
        relay.monitor_desktop_owner(owner, child, threading.Event(), interval=.001, grace=.01)
    assert child.terminated == 1


def registry_and_diagnostics():
    with tempfile.TemporaryDirectory(prefix='cockdex-owned-lifetime-') as directory:
        registry = Path(directory) / 'active.json'
        owner = {'schemaVersion': 1, 'pid': 101, 'enginePid': 102, 'epoch': 'fixture-a'}
        other = {**owner, 'epoch': 'fixture-b'}
        registry.write_text(json.dumps(other))
        assert not relay.release_registry(registry, owner)
        assert json.loads(registry.read_text()) == other
        registry.write_text(json.dumps(owner))
        assert relay.release_registry(registry, owner) and not registry.exists()
        registry.write_text('invalid-owner')
        assert not relay.release_registry(registry, owner)
        registry.write_text(json.dumps(other))
        with patch.object(relay, 'process_alive', return_value=True):
            try: relay.publish_registry(registry, owner)
            except relay.RegistryConflictError: pass
            else: raise AssertionError('Live owner was displaced')
        original = registry.read_bytes()
        assert relay.publish_instance_status(registry, {**owner, 'token': 'DO-NOT-STORE'}, 'registration_conflict')
        status = json.loads((Path(directory) / 'instance-101.json').read_text())
        assert status['state'] == 'registration_conflict' and 'token' not in status
        assert registry.read_bytes() == original
        assert not list(Path(directory).glob('*.tmp'))


def actual_same_child_eof():
    # A real isolated Python child proves EOF cleanup releases its own HTTP
    # registry, even when Desktop stdin remains blocked. No model/host involved.
    class BlockedInput:
        def __init__(self): self.release = threading.Event()
        def read(self, count):
            self.release.wait(3)
            return b''
    with tempfile.TemporaryDirectory(prefix='cockdex-owned-engine-') as directory:
        registry = Path(directory) / 'active.json'
        original_input, output = BlockedInput(), io.BytesIO()
        started = time.monotonic()
        owner = relay.DesktopLifetimeOwner(11, 123, 'fixture/main',
                                          lambda: time.monotonic() - started < .1, lambda: None)
        real_monitor = relay.monitor_desktop_owner
        def quick(*args, **kwargs):
            return real_monitor(*args, **{**kwargs, 'interval': .01, 'grace': 1})
        try:
            with patch.object(relay, 'monitor_desktop_owner', side_effect=quick):
                result = relay.run_relay([sys.executable, '-c',
                    'import sys;sys.stdin.buffer.read();sys.stdout.buffer.write(b"owned-eof")'],
                    registry, stdin=original_input, stdout=output, desktop_owner=owner)
            assert result == 0 and output.getvalue() == b'owned-eof'
            assert not registry.exists()
        finally:
            original_input.release.set()


ancestry()
lifetime()
registry_and_diagnostics()
actual_same_child_eof()
print('PASS owner lifetime: outermost package host, frozen/utility ancestry, exact creation, unknown/alive fail-safe, confirmed death EOF, bounded own-child termination, PID reuse, epoch cleanup, conflict diagnostics, real isolated child EOF')
