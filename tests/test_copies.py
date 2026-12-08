import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from compare import DeviceBook, LibraryBook, compare
from copies import copy_format, duplicate_groups, validate_selection


def device(path, book_id=None, title='Novel', authors=('Author',)):
    return DeviceBook(path, title, authors, library_id=book_id)


class CopyTests(unittest.TestCase):
    def test_only_confirmed_selected_groups_are_offered_and_both_files_are_visible(self):
        a = device('Main memory: Books/Novel.epub', 1)
        b = device('Main memory: Books/Novel.kepub.epub', 1)
        c = device('Card A: Books/Novel.epub', 1)
        other = [device(f'Main memory: other-{i}.epub', 2, 'Other') for i in range(2)]
        uncertain = device('Main memory: anonymous.epub', title='Novel', authors=())
        books = [LibraryBook(1, 'Novel', ('Author',)), LibraryBook(2, 'Other', ('Author',))]
        all_copies = [a, b, c, *other, uncertain]
        report = compare(books, {1}, reversed(all_copies))
        groups = duplicate_groups(report, {book.key: book for book in all_copies})
        self.assertEqual(groups, {1: (c, a, b)})
        self.assertEqual(validate_selection(groups, [b.key, c.key]), (b, c))
        self.assertEqual(validate_selection(groups, [a.key]), (a,))
        self.assertEqual(validate_selection(groups, []), ())
        for bad in ([a.key, b.key, c.key], [other[0].key], [uncertain.key], [a.key, a.key]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_selection(groups, bad)

    def test_collision_even_outside_group_invalidates_that_group(self):
        a = device('Main memory: Books/Long Name.EPUB', 1)
        b = device('Main memory: Books/other.epub', 1)
        alias = device('Main memory: file:///mnt/onboard/books/Long%20Name.epub', 2)
        books = [LibraryBook(1, 'One', ()), LibraryBook(2, 'Two', ())]
        for collision in (a, alias, device('Main memory: Books\\long name.epub', 1)):
            all_copies = [a, b, collision]
            report = compare(books, {1}, all_copies)
            groups = duplicate_groups(report, {book.key: book for book in all_copies})
            self.assertEqual(groups, {})
            with self.assertRaises(ValueError):
                validate_selection({1: (a, b, collision)}, [b.key])

    def test_stale_lookup_and_synthetic_row_numbers_are_excluded(self):
        a = device('Main memory: Books/a.epub', 1)
        b = device('Main memory: Books/b.epub', 1)
        missing = device('Main memory: Entry 3', 1)
        books = [LibraryBook(1, 'One', ())]
        report = compare(books, {1}, [a, b])
        self.assertEqual(duplicate_groups(report, {a.key: a}), {})
        self.assertEqual(duplicate_groups(report, {a.key: a, b.key: a}), {})
        report = compare(books, {1}, [a, missing])
        self.assertEqual(duplicate_groups(report, {a.key: a, missing.key: missing}), {})

    def test_keeper_requirement_is_per_book_across_a_batch(self):
        a, b, c, d = [device(f'Main memory: {n}.epub') for n in 'abcd']
        groups = {1: (a, b), 2: (c, d)}
        self.assertEqual(validate_selection(groups, [a.key, c.key]), (a, c))
        with self.assertRaisesRegex(ValueError, 'one copy'):
            validate_selection(groups, [a.key, b.key, c.key])

    def test_format_comes_from_storage_path(self):
        for path, expected in (
            ('Books/a.KePub.EPuB', 'KEPUB'), ('Books/a.KEPUB', 'KEPUB'), ('Books/a.epub', 'EPUB'),
            (r'.kobo\kepub\volume-1', 'Kobo KEPUB'), ('file:///mnt/onboard/.kobo/kepub/42', 'Kobo KEPUB'),
            ('novel.unknown', 'Unknown'), ('volume-1', 'Unknown'), ('not.kobo/kepub/42', 'Unknown'),
            ('novel.pdf', 'PDF'), ('book.cbz', 'CBZ'),
        ):
            with self.subTest(path=path):
                self.assertEqual(copy_format(device('Main memory: ' + path, title='novel.epub')), expected)


if __name__ == '__main__':
    unittest.main()
