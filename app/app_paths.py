"""Canonical Cockdex data paths and an atomic legacy-directory upgrade."""
import os
from pathlib import Path

APP_NAME = 'Cockdex'
APP_ID = 'com.riseon.cockdex'
LEGACY_DATA_NAME = 'CodexPoolMonitor'


class DataMigrationError(OSError):
    pass


def app_data(base=None):
    """Resolve only; importing an ordinary module never changes user files."""
    root = Path(base) if base is not None else Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local'))
    return root / APP_NAME


def integration_data(base=None):
    """Shared by packaged Codex tools and ordinary Cockdex Windows launches."""
    return (Path(base) if base is not None else Path.home()) / '.cockdex'


def migrate_app_data(base=None):
    """Move the complete state together, including identity, pairing and SQLite WALs.

    Never merge two installations or copy a potentially live SQLite database.
    A Windows sharing violation asks the caller to close the old app first.
    """
    target = app_data(base)
    legacy = target.with_name(LEGACY_DATA_NAME)
    if target.is_symlink() or legacy.is_symlink():
        raise DataMigrationError('Cockdex data migration refuses symbolic links')
    if not legacy.exists():
        if target.exists() and not target.is_dir():
            raise DataMigrationError('Cockdex data path is not a directory')
        return target
    if not legacy.is_dir():
        raise DataMigrationError('Legacy Cockdex data path is not a directory')
    if target.exists():
        # A permission grant for a not-yet-existing file may materialize an
        # empty directory at that exact filename. It contains no app data.
        # Remove only this known empty placeholder, never a real credential.
        placeholder = target / 'fcm-service-account.json'
        if (target.is_dir() and list(target.iterdir()) == [placeholder]
                and placeholder.is_dir() and not placeholder.is_symlink()
                and not any(placeholder.iterdir()) and (legacy / placeholder.name).is_file()):
            try:
                placeholder.rmdir()
            except OSError as error:
                raise DataMigrationError('Windows denied removing an empty permission placeholder. Open Cockdex normally under your Windows account to complete migration.') from error
        if not target.is_dir() or any(target.iterdir()):
            raise DataMigrationError('Both Cockdex and legacy data exist; keep both intact and resolve the data conflict before starting')
        target.rmdir()  # Only a verified empty target, never application data.
    try:
        legacy.rename(target)
    except OSError as error:
        raise DataMigrationError('Cannot move Cockdex data: access was denied or files are still in use. Close the old tray and open the new Cockdex normally under your Windows account.') from error
    return target


def integration_key_path(base=None):
    """Read-only compatibility while an already-running old app is being updated."""
    canonical = app_data(base) / 'desktop-permission-hook.key'
    legacy = canonical.parent.with_name(LEGACY_DATA_NAME) / canonical.name
    return canonical if canonical.is_file() or not legacy.is_file() else legacy
