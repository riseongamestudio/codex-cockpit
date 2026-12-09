"""Local quota observations. Records percentages only, never credentials or prompts."""
from contextlib import closing
import hashlib
import math
from pathlib import Path
import sqlite3
import time

PERIODS = {"1h": 3600, "6h": 21600, "24h": 86400}
MAX_GAP = 1800


def number(value):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


def calculate(rows, now, seconds, account_count):
    cutoff = now - seconds
    first = min((r[1] for r in rows), default=now)
    last = max((r[1] for r in rows), default=now)
    start, end = max(cutoff, first), min(now, last)
    elapsed = max(0, end - start)
    bin_start = math.floor(cutoff / 600) * 600
    buckets = [{"start": max(cutoff, t), "end": min(now, t + 600), "consumed": None, "accounts": set(), "uncertain": False}
               for t in range(int(bin_start), int(now) + 1, 600) if t < now]
    previous = {}
    used = 0.0
    valid_accounts = set()
    resets = gaps = 0
    for key, observed, remaining, reset in rows:
        before = previous.get(key)
        previous[key] = (observed, remaining, reset)
        if before is None:
            continue
        at, old, old_reset = before
        overlap = min(observed, end) - max(at, start)
        if overlap <= 0 or observed <= at:
            continue
        if observed - at > MAX_GAP:
            gaps += 1
            for bucket in buckets:
                if min(observed, bucket["end"]) > max(at, bucket["start"]):
                    bucket["uncertain"] = True
            continue
        # A refill is not negative usage. We cannot reconstruct use across a reset.
        if remaining > old or (reset and old_reset and abs(reset - old_reset) > 60):
            resets += 1
            for bucket in buckets:
                if min(observed, bucket["end"]) > max(at, bucket["start"]):
                    bucket["uncertain"] = True
            continue
        used += max(0, old - remaining) * overlap / (observed - at)
        valid_accounts.add(key)
        for bucket in buckets:
            shared = min(observed, end, bucket["end"]) - max(at, start, bucket["start"])
            if shared > 0:
                bucket["consumed"] = (bucket["consumed"] or 0) + max(0, old - remaining) * shared / (observed - at)
                bucket["accounts"].add(key)
    missing = max(0, account_count - len(valid_accounts))
    ready = elapsed > 0 and bool(valid_accounts)
    for bucket in buckets:
        bucket["accounts"] = len(bucket["accounts"])
        bucket["lower_bound"] = bucket.pop("uncertain") or bucket["accounts"] < account_count
        if bucket["consumed"] is not None:
            bucket["consumed"] = round(bucket["consumed"], 3)
    return {
        "buckets": buckets,
        "rate": round(used * 3600 / elapsed, 2) if ready else None,
        "consumed": round(used, 2) if ready else None,
        "seconds": elapsed, "start": start, "end": end,
        "accounts": len(valid_accounts), "registered_accounts": account_count,
        "reset_intervals": resets, "gap_intervals": gaps,
        "lower_bound": bool(resets or gaps or missing),
        "stale": now - last > 1200,
    }


class QuotaUsage:
    def __init__(self, path):
        self.path = Path(path)
        self.snapshot = {"periods": {}, "error": None, "source_interval_minutes": 10}
        self._refresh_at = 0
        self._source_at = None
        self._ready = False

    def refresh(self, metadata, written_at, now=None):
        now = time.time() if now is None else now
        if now - self._refresh_at < 30 and written_at == self._source_at:
            return
        self._refresh_at = now
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.path, timeout=0.3)) as connection, connection:
                if not self._ready:
                    connection.execute("PRAGMA journal_mode=WAL")
                    connection.execute("CREATE TABLE IF NOT EXISTS quota_points (account_key TEXT NOT NULL, observed_at REAL NOT NULL, remaining REAL NOT NULL, reset_at REAL, PRIMARY KEY(account_key, observed_at)) WITHOUT ROWID")
                    connection.execute("CREATE INDEX IF NOT EXISTS quota_points_time ON quota_points(observed_at)")
                    self._ready = True
                if written_at != self._source_at:
                    points = []
                    for key, account in metadata.items():
                        observed = number(account.get("usage_updated_at"))
                        remaining = number(account.get("hourly_percentage"))
                        if (observed is None or now - observed > 1200 or observed > now + 60 or
                                remaining is None or not 0 <= remaining <= 100 or
                                account.get("hourly_window_present") is False):
                            continue
                        points.append((hashlib.sha256(str(key).encode()).hexdigest(), observed, remaining,
                                       number(account.get("hourly_reset_time"))))
                    connection.executemany("INSERT OR IGNORE INTO quota_points VALUES(?,?,?,?)", points)
                    connection.execute("DELETE FROM quota_points WHERE observed_at < ?", (now - 14 * 86400,))
                rows = list(connection.execute("SELECT account_key, observed_at, remaining, reset_at FROM quota_points WHERE observed_at >= ? ORDER BY observed_at, account_key", (now - 86400 - MAX_GAP,)))
            self._source_at = written_at
            periods = {name: calculate([r for r in rows if r[1] >= now - seconds - MAX_GAP], now, seconds, len(metadata))
                       for name, seconds in PERIODS.items()}
            self.snapshot = {"periods": periods, "error": None, "source_interval_minutes": 10}
        except (OSError, sqlite3.Error) as error:
            self.snapshot = {"periods": {}, "error": type(error).__name__, "source_interval_minutes": 10}
