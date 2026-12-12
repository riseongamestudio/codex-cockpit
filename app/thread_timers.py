"""Read-only, thread-scoped native automation metadata. Prompts never leave here."""
from datetime import datetime, timedelta, timezone
from itertools import product
import math
import os
from pathlib import Path
import re
import time
import tomllib
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from control import ControlError, identifier

_DAYS = {'MO': 0, 'TU': 1, 'WE': 2, 'TH': 3, 'FR': 4, 'SA': 5, 'SU': 6}
_DAY_NAMES = ['thứ Hai', 'thứ Ba', 'thứ Tư', 'thứ Năm', 'thứ Sáu', 'thứ Bảy', 'Chủ nhật']
MAX_FILES = 512
MAX_CONFIG_BYTES = 256 * 1024


def _schedule(raw, created_at, now):
    """Describe a deliberately bounded RRULE subset, with honest due provenance.

    The local scheduler's run ledger is unavailable: calculated dates describe
    the rule, never prove that a pending native run exists or has not run yet.
    """
    unknown = ('Lịch tùy chỉnh', None, 'unavailable')
    if not isinstance(raw, str) or not 0 < len(raw) <= 2048 or not isinstance(created_at, (int, float)) or isinstance(created_at, bool):
        return unknown
    try:
        local_zone = datetime.now().astimezone().tzinfo
        anchor = datetime.fromtimestamp(created_at / 1000, local_zone)
        rule, seen_start = None, False
        for line in raw.strip().splitlines():
            if line.startswith('DTSTART'):
                if seen_start:
                    return unknown
                seen_start = True
                match = re.fullmatch(r'DTSTART(?:;TZID=([A-Za-z0-9_+./-]{1,100}))?:(\d{8}T\d{6})(Z?)', line)
                if not match or match[1] and match[3]:
                    return unknown
                zone = ZoneInfo(match[1]) if match[1] else timezone.utc if match[3] else local_zone
                anchor = datetime.strptime(match[2], '%Y%m%dT%H%M%S').replace(tzinfo=zone)
            elif line.startswith('RRULE:') or line.startswith('FREQ='):
                if rule is not None:
                    return unknown
                rule = line.removeprefix('RRULE:')
            else:
                return unknown
        if rule is None:
            return unknown
        fields = {}
        for part in rule.split(';'):
            key, value = part.split('=', 1)
            if key in fields or not value:
                return unknown
            fields[key] = value
        if set(fields) - {'FREQ', 'INTERVAL', 'BYDAY', 'BYHOUR', 'BYMINUTE', 'BYSECOND', 'COUNT', 'UNTIL', 'WKST'}:
            return unknown
        freq = fields['FREQ']
        if freq not in {'MINUTELY', 'HOURLY', 'DAILY', 'WEEKLY'}:
            return unknown
        interval = int(fields.get('INTERVAL', '1'))
        count = int(fields['COUNT']) if 'COUNT' in fields else None
        if not 1 <= interval <= 1000 or count is not None and not 1 <= count <= 10000 or 'COUNT' in fields and 'UNTIL' in fields:
            return unknown
        if fields.get('WKST', 'MO') != 'MO':
            return unknown
        until = datetime.strptime(fields['UNTIL'], '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc) if 'UNTIL' in fields else None
        days = [_DAYS[key] for key in fields['BYDAY'].split(',')] if 'BYDAY' in fields else None
        if days is not None and len(set(days)) != len(days):
            return unknown
        def numbers(key, default, maximum):
            values = [int(value) for value in fields[key].split(',')] if key in fields else [default]
            if len(values) != len(set(values)) or any(not 0 <= value <= maximum for value in values):
                raise ValueError()
            return sorted(values)
        hours = numbers('BYHOUR', anchor.hour, 23)
        minutes = numbers('BYMINUTE', anchor.minute, 59)
        seconds = numbers('BYSECOND', anchor.second, 59)
        if len(hours) * len(minutes) * len(seconds) > 96:
            return unknown
        if freq in {'MINUTELY', 'HOURLY'}:
            if any(key in fields for key in ('BYDAY', 'BYHOUR', 'BYMINUTE', 'BYSECOND')):
                return unknown
            step = interval * (60 if freq == 'MINUTELY' else 3600)
            index = max(0, math.floor((now - anchor.timestamp()) / step) + 1)
            due = anchor.timestamp() + index * step
            label = ('Mỗi phút' if interval == 1 else f'Mỗi {interval} phút') if freq == 'MINUTELY' else ('Mỗi giờ' if interval == 1 else f'Mỗi {interval} giờ')
            valid = (count is None or index < count) and (until is None or due <= until.timestamp())
            return label, due if valid else None, 'calculated'
        clocks = ', '.join(f'{hour:02}:{minute:02}' + (f':{second:02}' if second else '') for hour, minute, second in product(hours, minutes, seconds))
        label = ('Hằng ngày' if interval == 1 else f'Mỗi {interval} ngày') if freq == 'DAILY' else ('Hằng tuần' if interval == 1 else f'Mỗi {interval} tuần')
        weekdays = days if days is not None else [anchor.weekday()] if freq == 'WEEKLY' else None
        if weekdays is not None:
            label += ' · ' + ', '.join(_DAY_NAMES[day] for day in weekdays)
        label += ' · ' + clocks
        if count == 1:
            label += ' · một lần'
        today = datetime.fromtimestamp(now, anchor.tzinfo).date()
        start = anchor.date() if count else max(anchor.date(), today - timedelta(days=1))
        if (today - start).days > 3660:
            return label, None, 'unavailable'
        seen = 0
        monday = anchor.date() - timedelta(days=anchor.weekday())
        for offset in range(min(4030, max(0, (today - start).days) + 367)):
            day = start + timedelta(days=offset)
            if freq == 'DAILY' and (day - anchor.date()).days % interval:
                continue
            if freq == 'WEEKLY' and (day - monday).days // 7 % interval:
                continue
            if weekdays is not None and day.weekday() not in weekdays:
                continue
            for hour, minute, second in product(hours, minutes, seconds):
                candidate = datetime(day.year, day.month, day.day, hour, minute, second, tzinfo=anchor.tzinfo)
                due = candidate.timestamp()
                if due < anchor.timestamp():
                    continue
                seen += 1
                if count is not None and seen > count or until is not None and candidate > until:
                    return label, None, 'calculated'
                if due > now:
                    return label, due, 'calculated'
        return label, None, 'unavailable'
    except (ValueError, KeyError, OverflowError, OSError, ZoneInfoNotFoundError):
        return unknown


class ThreadTimers:
    def __init__(self, home=None):
        # Resolve at construction rather than silently substituting another home.
        self.home = Path(home if home is not None else os.environ.get('CODEX_HOME') or Path.home() / '.codex')

    def snapshot(self, thread_id, now=None):
        thread_id = identifier(thread_id)
        now = time.time() if now is None else now
        folder = self.home / 'automations'
        timers, incomplete = [], False
        if folder.is_symlink():
            return {'thread_id': thread_id, 'timers': [], 'read_only': True, 'incomplete': True}
        try:
            files = sorted(folder.glob('*/automation.toml'))
            incomplete = len(files) > MAX_FILES
            for path in files[:MAX_FILES]:
                try:
                    if path.is_symlink() or path.parent.is_symlink() or path.stat().st_size > MAX_CONFIG_BYTES:
                        incomplete = True
                        continue
                    data = tomllib.loads(path.read_text(encoding='utf-8'))
                    # Exact native per-thread binding; do not infer from prompts,
                    # cwd, names, another thread's route, or CLI destinations.
                    if data.get('target_thread_id') != thread_id:
                        continue
                    key = identifier(data.get('id'))
                    name, status = data.get('name'), data.get('status')
                    if (key != path.parent.name or type(data.get('version')) is not int or data['version'] != 1
                            or data.get('kind') != 'heartbeat' or status not in {'ACTIVE', 'PAUSED'}
                            or not isinstance(name, str) or not name.strip() or len(name) > 256 or '\0' in name):
                        incomplete = True
                        continue
                    schedule, due, source = _schedule(data.get('rrule'), data.get('created_at'), now)
                    timers.append({'id': key, 'name': name, 'status': status,
                        'status_label': 'Đang bật' if status == 'ACTIVE' else 'Tạm dừng',
                        'schedule_label': schedule, 'next_due_at': due if status == 'ACTIVE' else None,
                        'next_due_source': source if status == 'ACTIVE' else 'unavailable'})
                except (OSError, ValueError, TypeError, ControlError):
                    incomplete = True
        except OSError:
            incomplete = True
        return {'thread_id': thread_id, 'timers': timers, 'read_only': True, 'incomplete': incomplete}
