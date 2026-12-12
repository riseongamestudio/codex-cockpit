"""Effective 5h allowance for explicit weekly-only accounts; no live data."""
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

with tempfile.TemporaryDirectory(prefix='cockdex-pool-quota-') as profile, patch.dict(os.environ, {'LOCALAPPDATA': profile}):
    import server
    now = 1800000000
    def account(**values):
        return {'registered': True, 'auth_checked_at': now - 10, 'auth_error': False, **values}
    for weekly, expected in [(1, 7), (100, 700), (0, 0), (.5, 3.5)]:
        result = server.pool_health([account(hourly_window_present=False, weekly_window_present=True,
                                   hourly_percentage=None, weekly_percentage=weekly)], now)
        assert result['hourly_remaining'] == expected, result
        assert result['hourly_raw_remaining'] == expected, result
        assert result['hourly_accounts'] == (1 if weekly else 0) and result['weekly_remaining'] == weekly
    for window in (None, True):
        result = server.pool_health([account(hourly_window_present=window, weekly_window_present=True,
                                   hourly_percentage=None, weekly_percentage=100)], now)
        assert result['hourly_remaining'] is None and result['hourly_raw_remaining'] is None, result
    for weekly in (None, float('nan'), float('inf'), -1, 101, True):
        result = server.pool_health([account(hourly_window_present=False, weekly_window_present=True,
                                   hourly_percentage=80, weekly_percentage=weekly)], now)
        assert result['hourly_remaining'] is None, result
    result = server.pool_health([account(hourly_window_present=False, weekly_window_present=False,
                                weekly_percentage=100)], now)
    assert result['hourly_remaining'] is None, result
    result = server.pool_health([account(hourly_window_present=False, weekly_window_present=True,
                                weekly_percentage=100, auth_error=True)], now)
    assert result['hourly_remaining'] == 0 and result['hourly_raw_remaining'] == 700, result
    assert result['hourly_blocked_auth'] == 1 and result['auth_errors'] == 1
    mixed = server.pool_health([account(hourly_window_present=False, weekly_window_present=True, weekly_percentage=100),
                               account(hourly_window_present=True, weekly_window_present=True, hourly_percentage=80, weekly_percentage=50),
                               account(hourly_window_present=None, weekly_percentage=100),
                               account(hourly_window_present=False, weekly_window_present=True, weekly_percentage=50, auth_error=True)], now)
    assert mixed['hourly_remaining'] == 780 and mixed['hourly_raw_remaining'] == 1130, mixed
    assert mixed['hourly_usable_accounts'] == 2 and mixed['hourly_blocked_auth'] == 1
    server.MONITOR.stop()

print('PASS pool quota: weekly-only 1->7/100->700/0->0, no cap, unknown/invalid metadata excluded, auth blocks usable total, mixed genuine and converted windows')
