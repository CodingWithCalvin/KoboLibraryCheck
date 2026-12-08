"""Look up reading progress for specific copies in the current Kobo inventory."""

from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path
import sqlite3


STATUS = {'0': 'Unread', '1': 'Reading', '2': 'Finished', '3': 'Closed'}
READING_COLLECTION = {'2': 'Read', '1': 'Im_Reading', '3': 'Closed'}


def _driver_status(book):
    labels = getattr(book, 'kobo_collections', ()) or ()
    for status, label in READING_COLLECTION.items():
        if label in labels:
            return STATUS[status]
    return ''


def _state(status, percent, fallback):
    label = STATUS.get(str(status), fallback)
    try:
        value = float(percent)
    except (ValueError, TypeError, OverflowError):
        return label
    if not 0 <= value <= 100 or (label == 'Unread' and value == 0):
        return label
    text = f'{value:g}%'
    return f'{label} · {text}' if label else text


def _snapshot_stamp(path):
    # Immutable reads never create lock files and cannot see uncheckpointed WAL data.
    for suffix in ('-wal', '-journal'):
        sidecar = path.with_name(path.name + suffix)
        if sidecar.is_file() and sidecar.stat().st_size:
            return None
    return path.stat().st_mtime_ns


def _catalog_states(path, ids):
    stamp = _snapshot_stamp(path)
    if stamp is None:
        return {}
    rows = defaultdict(list)
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True, timeout=0)) as conn:
        columns = {row[1].lower() for row in conn.execute('PRAGMA table_info(content)')}
        if 'contentid' not in columns or not {'readstatus', '___percentread'} & columns:
            return {}
        status = 'ReadStatus' if 'readstatus' in columns else 'NULL'
        percent = '___PercentRead' if '___percentread' in columns else 'NULL'
        top_level = ' AND BookID IS NULL' if 'bookid' in columns else ''
        for start in range(0, len(ids), 200):
            batch = ids[start:start + 200]
            placeholders = ','.join('?' for _ in batch)
            sql = f'SELECT ContentID, {status}, {percent} FROM content WHERE ContentID IN ({placeholders}){top_level}'
            for content_id, state, percentage in conn.execute(sql, batch):
                rows[content_id].append((state, percentage))
    if _snapshot_stamp(path) != stamp:
        return {}
    return {content_id: values[0] for content_id, values in rows.items() if len(values) == 1}


def reading_states(gui, groups):
    """Return display strings by exact device key. Missing entries have no known state."""
    keys = {book.key for copies in groups.values() for book in copies}
    device = gui.device_manager.connected_device
    if not keys or device is None:
        return {}
    result = {}
    by_id = {}
    seen_ids = Counter()
    seen_keys = Counter()
    for storage, books in zip(('Main memory', 'Card A', 'Card B'), gui.booklists() or ()):
        for book in books or ():
            content_id = getattr(book, 'contentID', None)
            path = getattr(book, 'lpath', None) or content_id
            key = f'{storage}: {path}'
            if content_id:
                seen_ids[content_id] += 1
            if key in keys:
                seen_keys[key] += 1
                label = _driver_status(book)
                if label:
                    result[key] = label
                if content_id:
                    by_id[content_id] = key
    result = {key: state for key, state in result.items() if seen_keys[key] == 1}
    prefix = getattr(device, '_main_prefix', None)
    # A shared content ID cannot identify the reading position of one physical copy.
    ids = [cid for cid, key in by_id.items() if seen_ids[cid] == 1 and seen_keys[key] == 1]
    if not prefix or not ids:
        return result
    try:
        path = Path(prefix) / '.kobo' / 'KoboReader.sqlite'
        for content_id, (status, percent) in _catalog_states(path, ids).items():
            key = by_id[content_id]
            state = _state(status, percent, result.get(key, ''))
            if state:
                result[key] = state
    except (OSError, ValueError, sqlite3.Error):
        pass  # Reading progress is optional when the catalogue is busy or unavailable.
    return result
