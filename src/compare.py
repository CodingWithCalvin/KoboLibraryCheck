"""Reconcile one physical device inventory with a calibre virtual library."""

from collections import defaultdict
from dataclasses import dataclass, field
import re
import unicodedata


CATEGORIES = ('In both', 'Library only', 'Device only', 'Outside virtual library',
              'Extra device copy', 'Needs review')


@dataclass(frozen=True)
class LibraryBook:
    id: int
    title: str
    authors: tuple
    uuid: str = ''
    identifiers: dict = field(default_factory=dict)


@dataclass(frozen=True)
class DeviceBook:
    key: str
    title: str
    authors: tuple
    library_id: int | None = None
    uuid: str = ''
    identifiers: dict = field(default_factory=dict)
    kind: str = 'Book'
    mime: str = ''


@dataclass(frozen=True)
class Row:
    category: str
    title: str
    authors: str
    detail: str
    library_id: int | None = None
    device_key: str | None = None


@dataclass
class Report:
    library_total: int
    device_total: int
    matched_total: int
    rows: list
    counts: dict


def _text(value):
    text = unicodedata.normalize('NFKC', value or '').casefold()
    return ' '.join(re.findall(r'[^\W_]+', text, re.UNICODE))


def _author_names(authors):
    if isinstance(authors, str):
        return (authors,)
    return authors or ()


def _author_key(authors):
    names = tuple(sorted({_text(name) for name in _author_names(authors)} - {''}))
    return () if 'unknown' in names else names


def _title_parts(title):
    # Useful for suggesting a subtitle/article mismatch, never enough to confirm it.
    parts = re.split(r'[:：]|\s+[–—]\s+', title or '')
    return {re.sub(r'^(the|an|a) ', '', _text(part)) for part in parts} - {''}


def _isbn(value):
    value = re.sub(r'[\s-]', '', value).upper()
    if re.fullmatch(r'[0-9]{9}[0-9X]', value):
        digits = [int(digit) if digit != 'X' else 10 for digit in value]
        if sum((10 - i) * n for i, n in enumerate(digits)) % 11:
            return ''
        value = '978' + value[:9]
        checksum = sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(value))
        return value + str(-checksum % 10)
    if re.fullmatch(r'97[89][0-9]{10}', value):
        if sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(value)) % 10 == 0:
            return value
    return ''


def _edition_ids(identifiers):
    result = set()
    for typ, value in (identifiers or {}).items():
        typ = str(typ).strip().lower()
        value = str(value or '').strip()
        if typ == 'isbn':
            value = _isbn(value)
        elif typ in ('kobo', 'kobobooks', 'kobo_volume_id'):
            typ, value = 'kobo', value.casefold()
        elif typ == 'doi':
            value = value.casefold().removeprefix('https://doi.org/')
        else:
            continue
        if value:
            result.add((typ, value))
    return result


class _LibraryIndex:
    def __init__(self, books):
        self.by_id = {}
        self.by_uuid = defaultdict(set)
        self.by_identifier = defaultdict(set)
        self.by_title = defaultdict(set)
        self.by_title_author = defaultdict(set)
        self.by_part_author = defaultdict(set)
        self.editions = {}
        for book in books:
            self.by_id[book.id] = book
            if book.uuid:
                self.by_uuid[book.uuid.strip().casefold()].add(book.id)
            self.editions[book.id] = _edition_ids(book.identifiers)
            for identifier in self.editions[book.id]:
                self.by_identifier[identifier].add(book.id)
            title = _text(book.title)
            authors = _author_key(book.authors)
            if title:
                self.by_title[title].add(book.id)
                if authors:
                    self.by_title_author[title, authors].add(book.id)
                    for part in _title_parts(book.title):
                        self.by_part_author[part, authors].add(book.id)

    def match(self, book):
        """Return a confirmed ID, or possible IDs, plus a reason and preference rank."""
        claims = []
        if book.library_id in self.by_id:
            claims.append(({book.library_id}, 'calibre device link', 0))
        if book.uuid:
            uuids = self.by_uuid.get(book.uuid.strip().casefold())
            if uuids:
                claims.append((uuids, 'calibre UUID', 1))
        edition_ids = _edition_ids(book.identifiers)
        for kind, value in sorted(edition_ids):
            ids = self.by_identifier.get((kind, value))
            if ids:
                claims.append((ids, kind.upper(), 2))

        title = _text(book.title)
        authors = _author_key(book.authors)
        exact = self.by_title_author.get((title, authors), set())
        if claims:
            candidates = set.intersection(*(ids for ids, _, _ in claims))
            if not candidates:
                return None, set.union(*(ids for ids, _, _ in claims)), 'Device link or identifiers disagree.', 4
            reason = ', '.join(dict.fromkeys(label for _, label, _ in claims))
            if len(candidates) > 1 and candidates & exact:
                candidates = candidates & exact
                reason += ', title and authors'
            if len(candidates) == 1:
                return next(iter(candidates)), set(), f'Matched by {reason}.', claims[0][2]
            return None, candidates, f'Multiple entries share the same {reason}.', 4

        if len(exact) == 1:
            book_id = next(iter(exact))
            library_ids = self.editions[book_id]
            shared_types = {typ for typ, _ in edition_ids} & {typ for typ, _ in library_ids}
            if any(not {v for t, v in edition_ids if t == typ} & {v for t, v in library_ids if t == typ}
                   for typ in shared_types):
                return None, exact, 'Title and authors match but edition identifiers differ.', 4
            return book_id, set(), 'Matched by unique title and authors.', 3
        if exact:
            return None, exact, 'Multiple calibre entries have the same title and authors.', 4
        possible = set(self.by_title.get(title, ()))
        for part in _title_parts(book.title):
            possible.update(self.by_part_author.get((part, authors), ()))
        if possible:
            return None, possible, 'Similar title or incomplete or different author credits.', 4
        return None, set(), 'No matching entry was found in the current calibre library.', 4


def compare(library_books, selected_ids, device_books):
    """Each inventory row counts once. Library totals use distinct calibre book IDs."""
    index = _LibraryIndex(library_books)
    selected = set(selected_ids) & index.by_id.keys()
    device_books = list(device_books)
    matches = []
    related = defaultdict(int)
    for book in device_books:
        book_id, candidates, reason, rank = index.match(book)
        matches.append((rank, book, book_id, candidates, reason))
        for candidate in candidates & selected:
            related[candidate] += 1

    confirmed = set()
    rows = []
    for _, book, book_id, candidates, reason in sorted(matches, key=lambda item: (item[0], item[1].key)):
        if book_id is not None:
            reason += f' Calibre #{book_id} ({index.by_id[book_id].title}).'
            if book_id not in selected:
                category = 'Outside virtual library'
            elif book_id in confirmed:
                category = 'Extra device copy'
                reason += ' Another device entry already accounts for this calibre book.'
            else:
                category = 'In both'
                confirmed.add(book_id)
        elif candidates:
            category = 'Needs review'
            examples = [f'#{i} {index.by_id[i].title}' for i in sorted(candidates)[:4]]
            if len(candidates) > len(examples):
                examples.append(f'and {len(candidates) - len(examples)} more')
            reason += ' Possible calibre entries include ' + ', '.join(examples) + '.'
        else:
            category = 'Device only'
        if book.kind and book.kind != 'Book':
            reason += f' The device lists this as {book.kind}.'
        rows.append(Row(category, book.title, ' & '.join(_author_names(book.authors)), reason, book_id, book.key))

    for book_id in selected - confirmed:
        book = index.by_id[book_id]
        reason = 'No confirmed device match.'
        if book_id in related:
            reason += f' See Needs review for {related[book_id]} possible matching device entries.'
        rows.append(Row('Library only', book.title, ' & '.join(_author_names(book.authors)), reason, book_id))

    rows.sort(key=lambda row: (CATEGORIES.index(row.category), _text(row.title), row.library_id or 0, row.device_key or ''))
    counts = dict.fromkeys(CATEGORIES, 0)
    for row in rows:
        counts[row.category] += 1
    return Report(len(selected), len(device_books), len(confirmed), rows, counts)
