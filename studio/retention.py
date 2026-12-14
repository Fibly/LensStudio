"""Bounded per-user state: old runs, logs and checkpoints are pruned.

Retention runs once per launch on a background thread after the window opens.
It only removes items older than their limit or beyond a count limit, never
the newest ones, and never anything outside the Lens Studio user directory.
Imported bundle assets are durable document dependencies. Native documents
can reference them from any directory, so they cannot be pruned by age/count.
"""
import logging
import shutil
import time
from pathlib import Path

DAY = 24 * 3600
# (subdirectory or pattern, keep newest, maximum age in days)
POLICY = (
    ('analysis-runs', 50, 30),
    ('startup', 20, 30),
    ('tolerance-checkpoints', 20, 30),
    ('jitter-checkpoints', 20, 30),
    ('sweeps', 50, 60),
)


def _entries(folder):
    try:
        return sorted(folder.iterdir(), key=lambda item: item.stat().st_mtime, reverse=True)
    except OSError:
        return []


def _remove(item):
    try:
        shutil.rmtree(item) if item.is_dir() else item.unlink()
        return True
    except OSError:
        return False


def prune(root=None, now=None, only=None):
    """Prune the user directory; returns the number of removed items.
    only names one policy folder, for pruning while the application runs."""
    if root is None:
        from .runtime import user_directory
        root = user_directory()
    root = Path(root)
    now = time.time() if now is None else now
    removed = 0
    for name, keep, days in POLICY:
        if only is not None and name != only:
            continue
        for index, item in enumerate(_entries(root / name)):
            try:
                age = now - item.stat().st_mtime
            except OSError:
                continue
            if index >= keep or age > days * DAY:
                removed += _remove(item)
    if only is not None:
        return removed
    # Native fault logs: empty ones are noise; keep the newest twenty others.
    faults = sorted(root.glob('native-fault-*.log'), key=lambda item: item.stat().st_mtime, reverse=True)
    kept = 0
    for item in faults:
        try:
            empty = item.stat().st_size == 0
        except OSError:
            continue
        if empty or kept >= 20:
            removed += _remove(item)
        else:
            kept += 1
    if removed:
        logging.getLogger('LensStudio').info('Retention removed %d old items from %s', removed, root)
    return removed


def prune_in_background():
    import threading

    def work():
        try:
            prune()
        except Exception:
            logging.getLogger('LensStudio').exception('Retention failed')
    threading.Thread(target=work, name='LensStudio-retention', daemon=True).start()
