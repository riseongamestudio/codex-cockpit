"""Persist Windows alert preferences independently of paired phone sessions."""
import json
from pathlib import Path
import threading


class NotificationPreferences:
    def __init__(self, folder):
        self.path = Path(folder) / 'notification-preferences.json'
        self.lock = threading.Lock()
        self.values = {'questions': False, 'completions': False}
        try:
            saved = json.loads(self.path.read_text(encoding='utf8'))
            if isinstance(saved, dict):
                self.values.update({k: saved[k] for k in self.values if type(saved.get(k)) is bool})
        except (OSError, ValueError):
            pass

    def snapshot(self):
        with self.lock:
            return dict(self.values)

    def update(self, patch):
        if (not isinstance(patch, dict) or not patch or set(patch) - self.values.keys()
                or any(type(value) is not bool for value in patch.values())):
            raise ValueError('Cài đặt thông báo không hợp lệ.')
        with self.lock:
            values = self.values | patch
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix('.tmp')
            try:
                temporary.write_text(json.dumps(values), encoding='utf8')
                temporary.replace(self.path)
            finally:
                temporary.unlink(missing_ok=True)
            self.values = values
            return dict(values)
