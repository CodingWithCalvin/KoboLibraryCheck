"""Copy reading history between two confirmed device editions of one calibre book."""

from collections import Counter
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory

from calibre.gui2 import FunctionDispatcher
try:
    from calibre.devices.kobo.db import kobo_db_lock
except ImportError:  # Older Kobo drivers serialize their writes on the device job thread.
    kobo_db_lock = None

from .compare import compare
from .copies import duplicate_groups
from .inventory import snapshot
from .reading import READING_COLLECTION


class HistoryError(ValueError):
    pass


@dataclass(frozen=True)
class ReadingHistory:
    status: object
    percent: object
    last_read: object
    first_time: object


@dataclass(frozen=True)
class HistoryPlan:
    virtual_library: str
    library_id: int
    source_key: str
    target_key: str
    content_ids: tuple
    source_history: ReadingHistory
    target_history: ReadingHistory
    device: object
    library: object
    main_list: object
    path: Path
    catalog_identity: tuple


_COLUMNS = 'ReadStatus, ___PercentRead, DateLastRead, FirstTimeReading'


def _histories(connection, ids):
    # A content ID may appear as the parent of many chapters. Only the two
    # top-level rows hold the reading history we intend to change.
    results = {}
    for content_id, *values in connection.cursor().execute(
        'SELECT ContentID, ' + _COLUMNS + ' FROM content '
        'WHERE BookID IS NULL AND ContentID IN (?, ?)', ids
    ):
        if content_id in results:
            raise HistoryError('More than one Kobo record identifies the same edition.')
        results[content_id] = ReadingHistory(*values)
    if set(results) != set(ids):
        raise HistoryError('One of the selected editions is missing from the Kobo catalog.')
    return tuple(results[cid] for cid in ids)


def _file_stamp(path):
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _preview_history(path, ids, needs_copy):
    wal = path.with_name(path.name + '-wal')
    journal = path.with_name(path.name + '-journal')

    def files_state():
        if journal.is_file() and journal.stat().st_size:
            raise HistoryError('The Kobo catalog has an active journal. Try again after the device job finishes.')
        return _file_stamp(path), _file_stamp(wal) if wal.is_file() else None

    def read(local, options):
        with closing(sqlite3.connect(local.as_uri() + options, uri=True, timeout=0)) as db:
            return _histories(db, ids)

    if kobo_db_lock is not None and not kobo_db_lock.acquire(blocking=False):
        raise HistoryError('Calibre is using the Kobo catalog. Try again after the device job finishes.')
    try:
        stamp, wal_stamp = files_state()
        if needs_copy or (wal_stamp and wal_stamp[2]):
            # SQLite may create shared-memory files even with mode=ro. Read
            # a private snapshot with its WAL, so merely previewing cannot
            # create sidecars or checkpoint the database on the reader.
            with TemporaryDirectory() as work:
                local = Path(work) / path.name
                shutil.copyfile(path, local)
                if wal_stamp and wal_stamp[2]:
                    shutil.copyfile(wal, Path(work) / wal.name)
                histories = read(local, '?mode=rw')
        else:
            histories = read(path, '?mode=ro&immutable=1')
        if files_state() != (stamp, wal_stamp):
            raise HistoryError('The Kobo catalog changed while being read. Preview the copies again.')
        return histories, stamp[:2]
    except (OSError, sqlite3.Error) as err:
        raise HistoryError(f'Could not read the reading history from the Kobo catalog: {err}') from err
    finally:
        if kobo_db_lock is not None:
            kobo_db_lock.release()


def _content_ids(gui, keys):
    ids_by_key = {}
    counts = Counter()
    pending = set()
    for storage, view in (('Main memory', gui.memory_view), ('Card A', gui.card_a_view), ('Card B', gui.card_b_view)):
        model = view.model()
        for items in model.marked_for_deletion.values():
            pending.update(getattr(book, 'contentID', None) for book in items)
        for book in model.db:
            cid = getattr(book, 'contentID', None)
            if not cid:
                continue
            counts[cid] += 1
            key = f'{storage}: {book.lpath or cid}'
            if key in keys:
                if key in ids_by_key:
                    raise HistoryError('A selected device path is ambiguous.')
                ids_by_key[key] = cid
    if keys - ids_by_key.keys() or any(counts[cid] != 1 for cid in ids_by_key.values()):
        raise HistoryError('Each selected copy needs a unique Kobo catalog identifier.')
    if pending.intersection(ids_by_key.values()):
        raise HistoryError('Calibre is already removing one of these copies.')
    return ids_by_key


def prepare_history(gui, virtual_library_name, source_key, target_key):
    if not source_key or not target_key or source_key == target_key:
        raise HistoryError('Choose two different copies of the same book.')
    try:
        library, selected, device_books = snapshot(gui, virtual_library_name)
    except ValueError as err:
        raise HistoryError(str(err)) from err
    report = compare(library, selected, device_books)
    groups = duplicate_groups(report, {book.key: book for book in device_books})
    keys = {source_key, target_key}
    for book_id, copies in groups.items():
        if keys <= {copy.key for copy in copies}:
            break
    else:
        raise HistoryError('Choose two confirmed copies of the same virtual-library entry.')
    ids_by_key = _content_ids(gui, keys)
    ids = (ids_by_key[source_key], ids_by_key[target_key])
    device = gui.device_manager.connected_device
    if device is None or not device._main_prefix:
        raise HistoryError('Reconnect the Kobo and preview the transfer again.')
    path = Path(device._main_prefix) / '.kobo' / 'KoboReader.sqlite'
    needs_copy = getattr(getattr(device, 'db_manager', None), 'needs_copy', False)
    (source, target), identity = _preview_history(path, ids, needs_copy)
    if source == target:
        raise HistoryError('Both copies already have the same reading history.')
    return HistoryPlan(virtual_library_name, book_id, source_key, target_key, ids, source, target,
                       device, gui.current_db, gui.booklists()[0], path, identity)


@contextmanager
def _transaction(device):
    if hasattr(device, 'database_transaction'):
        # Current drivers coordinate access and copy back the transaction on
        # systems that need a temporary database to work with the Kobo.
        with device.database_transaction() as connection:
            yield connection
    else:
        # Older drivers open their path directly in APSW. Omit its CREATE
        # flag so a disconnection cannot leave an empty catalog in its place.
        import apsw
        with closing(apsw.Connection(device.device_database_path(), flags=apsw.SQLITE_OPEN_READWRITE)) as connection, connection:
            yield connection


def _copy_history(connection, plan):
    source, target = _histories(connection, plan.content_ids)
    if (source, target) != (plan.source_history, plan.target_history):
        raise HistoryError('Reading history changed after the preview. Review the current values again.')
    cursor = connection.cursor()
    cursor.execute('UPDATE content SET ReadStatus=?, ___PercentRead=?, DateLastRead=?, FirstTimeReading=? '
                   'WHERE ContentID=? AND BookID IS NULL',
                   (source.status, source.percent, source.last_read, source.first_time, plan.content_ids[1]))
    if cursor.execute('SELECT changes()').fetchone()[0] != 1 or _histories(connection, plan.content_ids) != (source, source):
        raise HistoryError('The reading-history update could not be verified. Rolling back.')


def _replace_reading_collection(labels, new_label, shelves=()):
    # A real shelf can share a name with a status generated by the Kobo driver.
    kept = [name for name in labels or () if name not in READING_COLLECTION.values() or name in shelves]
    if new_label:
        kept.append(new_label)
    return list(dict.fromkeys(kept))


def refresh_history_collections(gui, plan):
    """Update calibre's Device view after the destination's transaction commits."""
    if (gui.device_manager.connected_device is not plan.device or gui.current_db is not plan.library
            or gui.memory_view.model().db is not plan.main_list):
        return
    storage, _, path = plan.target_key.partition(': ')
    view = {'Main memory': gui.memory_view, 'Card A': gui.card_a_view, 'Card B': gui.card_b_view}[storage]
    model = view.model()
    for book in model.db:
        cid = getattr(book, 'contentID', None)
        if cid == plan.content_ids[1] and (book.lpath or cid) == path:
            label = READING_COLLECTION.get(str(plan.source_history.status))
            shelves = getattr(book, 'current_shelves', ()) or ()
            book.kobo_collections = _replace_reading_collection(getattr(book, 'kobo_collections', ()), label)
            book.device_collections = _replace_reading_collection(book.device_collections, label, shelves)
            model.research()  # Reapply the Device view's current filter and sort.
            return


def queue_history(gui, plan, on_done):
    """Revalidate the reviewed editions and serialize the transaction with other Kobo jobs."""
    fresh = prepare_history(gui, plan.virtual_library, plan.source_key, plan.target_key)
    if (fresh.device is not plan.device or fresh.library is not plan.library or
            fresh.main_list is not plan.main_list or fresh != plan):
        raise HistoryError('The device, selected copies or reading history changed. Review the transfer again.')
    manager = gui.device_manager
    main_model = gui.memory_view.model()

    def write():
        if (manager.connected_device is not plan.device or main_model.db is not plan.main_list or
                gui.current_db is not plan.library or _file_stamp(plan.path)[:2] != plan.catalog_identity):
            raise HistoryError('The connected device or library changed. Preview the transfer again.')
        if not plan.device.modify_database_check('copy reading history'):
            raise HistoryError('The Kobo driver has disabled database edits for this device.')
        with _transaction(plan.device) as connection:
            _copy_history(connection, plan)

    def finished(job):
        try:
            if not job.failed:
                refresh_history_collections(gui, plan)
        finally:
            on_done(job)

    return manager.create_job(write, FunctionDispatcher(finished), 'Copy Kobo reading history', args=[])
