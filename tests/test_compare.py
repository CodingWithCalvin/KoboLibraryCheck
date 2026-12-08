import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from compare import DeviceBook, LibraryBook, compare


class ComparisonTests(unittest.TestCase):
    def assert_totals(self, report):
        counts = report.counts
        self.assertEqual(report.library_total, counts['In both'] + counts['Library only'])
        self.assertEqual(report.device_total, sum(counts.values()) - counts['Library only'])
        self.assertEqual(report.matched_total, counts['In both'])
        self.assertEqual(report.device_total - report.library_total,
                         counts['Outside virtual library'] + counts['Extra device copy']
                         + counts['Device only'] + counts['Needs review'] - counts['Library only'])

    def test_device_list_is_compared_to_the_entire_library_before_virtual_membership(self):
        library = [LibraryBook(1, 'Included', ('A',)), LibraryBook(2, 'Missing', ('A',)),
                   LibraryBook(3, 'Another genre', ('B',))]
        device = [DeviceBook('/one', 'Included', ('A',)), DeviceBook('/copy', 'Old title', (), library_id=1),
                  DeviceBook('/other', 'Another genre', ('B',)), DeviceBook('/new', 'New', ('B',))]
        report = compare(library, {1, 2}, device)
        self.assert_totals(report)
        self.assertEqual((report.library_total, report.device_total, report.matched_total), (2, 4, 1))
        categories = {r.device_key: r.category for r in report.rows}
        self.assertEqual(categories, {'/copy': 'In both', '/one': 'Extra device copy', '/other': 'Outside virtual library',
                                      '/new': 'Device only', None: 'Library only'})
        self.assertEqual(report.rows, compare(reversed(library), {1, 2}, reversed(device)).rows)

    def test_same_title_and_authors_in_multiple_calibre_entries_needs_review(self):
        library = [LibraryBook(1, 'A Book', ('B',)), LibraryBook(2, 'A Book', ('B',))]
        report = compare(library, {1}, [DeviceBook('x', 'A Book', ('B',))])
        self.assert_totals(report)
        self.assertEqual(report.counts['Needs review'], 1)
        self.assertEqual(report.counts['Library only'], 1)
        self.assertIn('Needs review', next(row.detail for row in report.rows if row.category == 'Library only'))

    def test_uuid_identifies_different_metadata_and_conflicting_known_ids_need_review(self):
        library = [LibraryBook(1, 'Title A', ('A',), uuid='aa'), LibraryBook(2, 'Title B', ('B',), uuid='bb')]
        report = compare(library, {1, 2}, [DeviceBook('a', 'Old title', (), uuid='AA'),
                                            DeviceBook('b', 'Title A', ('A',), library_id=1, uuid='bb')])
        self.assert_totals(report)
        self.assertEqual(report.counts['In both'], 1)
        self.assertEqual(report.counts['Needs review'], 1)

    def test_isbn10_and_isbn13_match_and_conflicting_editions_are_flagged(self):
        library = [LibraryBook(1, 'Book', ('A',), identifiers={'isbn': '9780306406157'})]
        report = compare(library, {1}, [DeviceBook('x', 'Another title', (), identifiers={'isbn': '0-306-40615-2'}),
                                         DeviceBook('y', 'Book', ('A',), identifiers={'isbn': '9780131103627'})])
        self.assert_totals(report)
        self.assertEqual(report.counts['In both'], 1)
        self.assertEqual(report.counts['Needs review'], 1)
        self.assertIn('edition', next(row.detail for row in report.rows if row.category == 'Needs review'))

    def test_author_order_unicode_and_punctuation(self):
        library = [LibraryBook(1, 'Café — Yesterday', ('S. Gray', 'N. Green'))]
        report = compare(library, {1}, [DeviceBook('x', 'CAFE\u0301: Yesterday', ('N Green', 'S Gray'))])
        self.assert_totals(report)
        self.assertEqual(report.counts['In both'], 1)

    def test_similar_titles_different_or_missing_authors_never_confirmed(self):
        library = [LibraryBook(1, 'The Door', ('A',)), LibraryBook(2, 'Unknown Writer', ('Unknown',))]
        device = [DeviceBook('prefix', 'Series: Door', ('A',)), DeviceBook('unknown', 'Unknown Writer', ('Unknown',)),
                  DeviceBook('author', 'The Door', ('Other',))]
        report = compare(library, {1, 2}, device)
        self.assert_totals(report)
        self.assertEqual(report.counts['Needs review'], 3)
        self.assertEqual(report.counts['Library only'], 2)
        self.assertEqual(report.matched_total, 0)

    def test_shared_identifier_is_ambiguous_until_disambiguated_by_metadata(self):
        library = [LibraryBook(1, 'Apple', ('A',), identifiers={'kobo': 'same'}),
                   LibraryBook(2, 'Pear', ('B',), identifiers={'kobobooks': 'same'})]
        devices = [DeviceBook('first', 'Apple', ('A',), identifiers={'kobo': 'same'}),
                   DeviceBook('second', 'Orange', ('C',), identifiers={'kobo': 'same'})]
        report = compare(library, {2}, devices)
        self.assert_totals(report)
        self.assertEqual(report.counts['Outside virtual library'], 1)
        self.assertEqual(report.counts['Needs review'], 1)

    def test_no_selection_and_empty_device(self):
        library = [LibraryBook(1, 'One', ('A',))]
        for ids, devices in ((set(), []), ({1}, []), (set(), [DeviceBook('one', 'One', ('A',))])):
            with self.subTest(ids=ids, devices=devices):
                report = compare(library, ids, devices)
                self.assert_totals(report)
                self.assertEqual(report.matched_total, 0)


if __name__ == '__main__':
    unittest.main()
