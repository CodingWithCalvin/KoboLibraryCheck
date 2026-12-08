"""Send confirmed, individual duplicate files through calibre's Kobo driver."""

import os
import stat
from collections import defaultdict
from dataclasses import dataclass

from calibre.gui2 import FunctionDispatcher

from .compare import compare
from .copies import duplicate_groups, validate_selection
from .inventory import snapshot


class RemovalError(ValueError):
    pass


@dataclass(frozen=True)
class _Copy:
    key: str
    library_id: int
    path: str
    content_id: str
    fingerprint: tuple
    model: object
    index: int


@dataclass
class RemovalPlan:
    name: str
    rows: tuple
    device: object
    main_list: object
    library: object
    targets: tuple
    survivors: dict


def _fingerprint(path):
    try:
        info = os.stat(path, follow_symlinks=False)
    except OSError as err:
        raise RemovalError('A device copy is no longer accessible. Refresh the comparison.') from err
    if not stat.S_ISREG(info.st_mode) or info.st_size <= 0:
        raise RemovalError('This device entry has no downloaded book file.')
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _copy(device, model, index, prefix, key, library_id):
    book = model.db[index]
    if not prefix or not book.lpath or not book.path or not getattr(book, 'contentID', None):
        raise RemovalError('Calibre has not identified a removable book file for this entry.')
    root = os.path.realpath(prefix)
    path = os.path.abspath(book.path)
    resolved = os.path.realpath(path)
    try:
        inside = os.path.commonpath((root, resolved)) == root
    except ValueError:
        inside = False  # Different Windows drives
    if (not inside or os.path.normcase(resolved) != os.path.normcase(os.path.abspath(os.path.join(root, book.lpath)))
            or os.path.normcase(resolved) != os.path.normcase(path)):
        raise RemovalError('The book path no longer resolves inside its Kobo storage location.')
    # The native driver derives the catalog row it removes from the path.
    # Verify it agrees with the exact book selected in the device model.
    normalized = device.normalize_path(path)
    extension = os.path.splitext(normalized)[1]
    content_type = (device.get_content_type_from_extension(extension) if extension
                    else device.get_content_type_from_path(normalized))
    if device.contentid_from_path(normalized, content_type) != book.contentID:
        raise RemovalError('The file path and Kobo catalog identifier disagree. Refresh the comparison.')
    return _Copy(key, library_id, path, book.contentID, _fingerprint(path), model, index)


def prepare_removal(gui, virtual_library_name, selected_rows):
    rows = tuple(selected_rows)
    if not rows or any(row.category not in ('In both', 'Extra device copy') or not row.device_key for row in rows):
        raise RemovalError('Select individual copies from a confirmed duplicate group.')
    wanted = {row.device_key: row for row in rows}
    try:
        library, selected, device_books = snapshot(gui, virtual_library_name)
        fresh = compare(library, selected, device_books)
        eligible = duplicate_groups(fresh, {book.key: book for book in device_books})
        validate_selection(eligible, [row.device_key for row in rows])
    except ValueError as err:
        raise RemovalError(str(err)) from err
    group_ids = {row.library_id for row in rows}
    groups = {row.device_key: row for row in fresh.rows
              if row.library_id in group_ids and row.category in ('In both', 'Extra device copy')}
    if any(groups.get(key) != row for key, row in wanted.items()):
        raise RemovalError('These device entries have changed. Refresh and select the copies again.')

    device = gui.device_manager.connected_device
    main_list = gui.booklists()[0]
    targets, survivors = [], defaultdict(list)
    content_counts, path_counts = defaultdict(int), defaultdict(int)
    pending = set()
    for storage, prefix, view in (
        ('Main memory', device._main_prefix, gui.memory_view),
        ('Card A', device._card_a_prefix, gui.card_a_view),
        ('Card B', device._card_b_prefix, gui.card_b_view),
    ):
        model = view.model()
        for items in model.marked_for_deletion.values():
            pending.update(os.path.normcase(os.path.abspath(book.path)) for book in items if book.path)
        for index, book in enumerate(model.db):
            if getattr(book, 'contentID', None):
                content_counts[book.contentID] += 1
            if book.path:
                path_counts[os.path.normcase(os.path.abspath(book.path))] += 1
            key = f'{storage}: {book.lpath}'
            if key not in groups:
                continue
            try:
                copy = _copy(device, model, index, prefix, key, groups[key].library_id)
            except RemovalError:
                if key in wanted:
                    raise
                continue  # An unavailable catalog record cannot protect the last downloaded copy.
            if key in wanted:
                targets.append(copy)
            else:
                survivors[copy.library_id].append(copy)
    if len(targets) != len(wanted):
        raise RemovalError('The selected file could not be resolved to exactly one device entry.')
    if any(content_counts[copy.content_id] != 1 or path_counts[os.path.normcase(copy.path)] != 1 for copy in targets):
        raise RemovalError('Multiple device entries share this file path or Kobo catalog identifier.')
    if any(os.path.normcase(copy.path) in pending for copy in targets):
        raise RemovalError('A removal is already pending for a selected copy.')
    survivors = {book_id: tuple(copy for copy in copies if os.path.normcase(copy.path) not in pending)
                 for book_id, copies in survivors.items()}
    if any(not survivors.get(book_id) for book_id in group_ids):
        raise RemovalError('Keep at least one downloaded copy of each book on the Kobo.')
    return RemovalPlan(virtual_library_name, rows, device, main_list, gui.current_db, tuple(targets), survivors)


def queue_removal(gui, plan):
    """Recheck after confirmation, then return the native device jobs."""
    fresh = prepare_removal(gui, plan.name, plan.rows)
    if (plan.device is not fresh.device or plan.main_list is not fresh.main_list or plan.library is not fresh.library
            or plan.targets != fresh.targets or plan.survivors != fresh.survivors):
        raise RemovalError('The device or its files changed during confirmation. Select the copies again.')

    manager = gui.device_manager
    memory = gui.iactions['Remove Books'].delete_memory
    main_model = gui.memory_view.model()

    def same_session():
        return manager.connected_device is plan.device and main_model.db is plan.main_list

    def remove_one(target):
        # This part runs on the serial device worker. Other device jobs may
        # have completed since the user confirmed, or the drive may be gone.
        if not same_session() or _fingerprint(target.path) != target.fingerprint:
            raise RemovalError('The Kobo or selected file changed. Nothing was removed by this job.')
        for survivor in plan.survivors[target.library_id]:
            try:
                if _fingerprint(survivor.path) == survivor.fingerprint:
                    break
            except RemovalError:
                continue
        else:
            raise RemovalError('The copy to keep is no longer on the Kobo. Removal was cancelled.')
        plan.device.delete_books([target.path], end_session=True)
        if os.path.exists(target.path):
            raise RemovalError('The Kobo driver did not remove the file. Refresh the comparison.')

    def finished(job):
        try:
            if same_session() or job.failed:
                # Native completion clears pending rows and recalculates In
                # Library / On Device. Never sync a newly connected reader.
                gui.books_deleted(job)
            else:
                model = memory[job][1]
                model.deletion_done(job, False)
        finally:
            memory.pop(job, None)

    jobs = []
    done = FunctionDispatcher(finished)
    for target in plan.targets:
        job = manager.create_job(remove_one, done, 'Remove duplicate from Kobo', args=[target])
        memory[job] = ([target.path], target.model)
        target.model.mark_for_deletion(job, [target.index], rows_are_ids=True)
        jobs.append(job)
    return tuple(jobs)
