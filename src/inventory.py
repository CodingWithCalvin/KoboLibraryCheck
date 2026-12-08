"""Take a read-only snapshot of the active calibre library and Kobo device lists."""

from calibre.devices.kobo.driver import KOBO
from calibre.utils.search_query_parser import ParseException

from .compare import DeviceBook, LibraryBook


class InventoryError(ValueError):
    """The requested library or device is unavailable for comparison."""


def saved_virtual_libraries(gui):
    libraries = gui.current_db.new_api.pref('virtual_libraries', {}) or {}
    return sorted(libraries, key=str.casefold)


def _device_inventory(gui, library_ids):
    device = gui.device_manager.connected_device
    if not isinstance(device, KOBO):
        raise InventoryError('Connect a Kobo by USB and choose Connect on its screen.')

    lists = gui.booklists()
    # calibre installs a generic empty BookList before scanning. A completed
    # Kobo scan supplies the driver's own list type, even when the Kobo is empty.
    if not lists or not isinstance(lists[0], device.booklist_class):
        raise InventoryError('Calibre is reading the Kobo. Refresh when its device book list is ready.')

    result = []
    for storage, booklist in zip(('Main memory', 'Card A', 'Card B'), lists):
        for index, book in enumerate(booklist or ()):
            content_id = getattr(book, 'contentID', None)
            path = book.lpath or content_id or f'Entry {index + 1}'
            identifiers = dict(book.get_identifiers())
            metadata = getattr(book, 'kobo_metadata', None)
            if metadata is not None and metadata.isbn:
                identifiers.setdefault('isbn', metadata.isbn)
            if content_id and not content_id.startswith('file:'):
                identifiers.setdefault('kobo', content_id)
            # application_id can survive in metadata.calibre after switching
            # libraries. Only trust it when calibre confirmed a current match.
            book_id = book.application_id if book.in_library else None
            if book_id not in library_ids:
                book_id = None
            labels = getattr(book, 'kobo_collections', ()) or ()
            kinds = [label for label in ('Recommendation', 'Preview', 'Archived', 'Expired',
                                         'Deleted', 'Audiobook', 'OverDrive', 'Kobo Plus') if label in labels]
            if not kinds:
                kinds.append('Sideloaded' if getattr(book, 'is_sideloaded', False) else 'Kobo book')
            result.append(DeviceBook(key=f'{storage}: {path}', title=book.title or '',
                                     authors=tuple(book.authors or ()), library_id=book_id,
                                     uuid=book.uuid or '', identifiers=identifiers, kind=', '.join(kinds),
                                     mime=getattr(book, 'mime', '') or ''))
    return result


def snapshot(gui, virtual_library_name):
    db = gui.current_db
    cache = db.new_api
    libraries = cache.pref('virtual_libraries', {}) or {}
    if virtual_library_name not in libraries:
        raise InventoryError('Choose a saved virtual library in the current calibre library.')
    ids = cache.all_book_ids()
    device_books = _device_inventory(gui, ids)
    try:
        # Use the GUI's search implementation so marked, in_tag_browser and
        # ondevice work. Ignore any search or other virtual library on screen.
        selected = db.data.search_getting_ids(libraries[virtual_library_name], '',
                                              use_virtual_library=False, sort_results=False)
    except ParseException as err:
        raise InventoryError(f'Calibre could not evaluate “{virtual_library_name}”: {err}') from err
    titles = cache.all_field_for('title', ids)
    authors = cache.all_field_for('authors', ids)
    uuids = cache.all_field_for('uuid', ids)
    identifiers = cache.all_field_for('identifiers', ids)
    library_books = [
        LibraryBook(id=book_id, title=titles.get(book_id) or '', authors=tuple(authors.get(book_id) or ()),
                    uuid=uuids.get(book_id) or '', identifiers=dict(identifiers.get(book_id) or {}))
        for book_id in ids
    ]
    return library_books, set(selected), device_books
