"""Identify selectable Kobo copies using confirmed matches and device paths."""

from collections import Counter, defaultdict
import posixpath
import re
import unicodedata
from urllib.parse import unquote


def _storage_path(key):
    storage, separator, path = (key or '').partition(': ')
    if not separator:
        storage, path = '', storage
    path = path.replace('\\', '/')
    if path.lower().startswith('file:///'):
        path = unquote(path[7:])
    return storage, path


def _identity(key):
    storage, path = _storage_path(key)
    if not path or re.fullmatch(r'Entry [0-9]+', path):
        # The inventory uses a row number when neither a path nor a content ID exists.
        return None
    path = unicodedata.normalize('NFC', posixpath.normpath(path)).casefold()
    if storage == 'Main memory' and path.startswith('/mnt/onboard/'):
        path = path[len('/mnt/onboard/'):]
    elif storage == 'Card A' and path.startswith('/mnt/sd/'):
        path = path[len('/mnt/sd/'):]
    return storage.casefold(), path


def copy_format(book):
    """Display a format only when the device path identifies one."""
    _, path = _storage_path(book.key)
    path = path.casefold()
    if path.endswith(('.kepub.epub', '.kepub')):
        return 'KEPUB'
    directory, name = posixpath.split(path)
    if directory.split('/')[-2:] == ['.kobo', 'kepub'] and name and '.' not in name:
        return 'Kobo KEPUB'
    suffix = posixpath.splitext(name)[1].lstrip('.')
    if suffix in {'epub', 'pdf', 'cbz', 'cbr', 'mobi', 'fb2', 'txt', 'rtf', 'html', 'xhtml', 'htm'}:
        return suffix.upper()
    return 'Unknown'


def duplicate_groups(report, device_by_key):
    """Return all distinct device copies of each confirmed selected-library book."""
    groups = defaultdict(list)
    primaries = Counter()
    identities = Counter(_identity(row.device_key) for row in report.rows if row.device_key)
    for row in report.rows:
        if row.library_id is None or row.category not in ('In both', 'Extra device copy'):
            continue
        groups[row.library_id].append(row.device_key)
        if row.category == 'In both':
            primaries[row.library_id] += 1

    result = {}
    for book_id, keys in sorted(groups.items()):
        if primaries[book_id] != 1 or len(keys) < 2:
            continue
        if any(key not in device_by_key or device_by_key[key].key != key or
               _identity(key) is None or identities[_identity(key)] != 1 for key in keys):
            continue
        result[book_id] = tuple(device_by_key[key] for key in sorted(keys, key=_identity))
    return result


def validate_selection(groups, selected_keys):
    """Return the exact copies authorized by the selection, keeping one per group."""
    selected = tuple(selected_keys)
    if not selected:
        return ()
    requested = set(selected)
    if len(requested) != len(selected):
        raise ValueError('A device copy was selected more than once.')
    identities = Counter(_identity(book.key) for copies in groups.values() for book in copies)
    allowed = {}
    for copies in groups.values():
        if not any(book.key in requested for book in copies):
            continue
        if any(_identity(book.key) is None or identities[_identity(book.key)] != 1 for book in copies):
            raise ValueError('The device paths do not uniquely identify each copy in this group.')
        if all(book.key in requested for book in copies):
            raise ValueError('Keep at least one copy of each book on the Kobo.')
        allowed.update((book.key, book) for book in copies)
    if requested - allowed.keys():
        raise ValueError('A selected file does not belong to a confirmed duplicate group.')
    return tuple(allowed[key] for key in selected)
