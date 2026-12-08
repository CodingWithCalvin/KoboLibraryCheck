import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class CopyChooserTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('calibre-debug'), 'requires calibre and Qt')
    def test_review_specific_copies(self):
        with tempfile.TemporaryDirectory() as profile:
            env = dict(os.environ, CALIBRE_CONFIG_DIRECTORY=profile, QT_QPA_PLATFORM='offscreen')
            env.pop('CALIBRE_OVERRIDE_DATABASE_PATH', None)
            subprocess.run(['calibre-debug', '-e', str(Path(__file__).resolve())],
                           env=env, check=True, timeout=45)


def exercise_chooser():
    from calibre.gui2 import Application
    from qt.core import QDialog, QDialogButtonBox, QPlainTextEdit, Qt

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from src.chooser import CopyChooser, confirmation_dialog, confirmation_text
    from src.compare import DeviceBook

    app = Application([])
    check = unittest.TestCase()

    def copy(path, title, source, isbn=''):
        return DeviceBook('Main memory: ' + path, title, ('A. Author',), kind=source,
                          identifiers={'isbn': isbn}, mime='application/x-kobo-epub+zip')

    finished = copy('Books/First.kepub.epub', 'First', 'Sideloaded')
    store = copy('.kobo/kepub/volume-1', 'First', 'Kobo book', '9780000000002')
    side = copy('Books/Second.kepub.epub', 'Second', 'Sideloaded')
    edition_a = copy('.kobo/kepub/volume-2', 'Second', 'Kobo book', '9780000000019')
    edition_b = copy('.kobo/kepub/volume-3', 'Second', 'Kobo book', '9780000000026')
    groups = {1: (finished, store), 2: (side, edition_a, edition_b)}
    reading = {finished.key: 'Finished · 100%', store.key: 'Unread'}
    chooser = CopyChooser(None, groups, reading)
    chooser.show()
    app.processEvents()

    table = chooser.table
    headings = {table.horizontalHeaderItem(c).text(): c for c in range(table.columnCount())}
    rows = {table.item(i, headings['File on Kobo']).text(): i for i in range(table.rowCount())}
    check.assertEqual(set(rows), {b.key for group in groups.values() for b in group})

    def cell(book, column):
        return table.item(rows[book.key], headings[column])

    def select(book, checked=True):
        cell(book, 'Remove').setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    check.assertEqual(chooser.selected_keys(), ())
    check.assertFalse(chooser.review.isEnabled())
    for book in (finished, store, side, edition_a, edition_b):
        check.assertEqual(cell(book, 'Remove').checkState(), Qt.CheckState.Unchecked)
        check.assertEqual(cell(book, 'Source').text(), book.kind)
        check.assertEqual(cell(book, 'Kobo format').text(), 'Kobo EPUB')
    check.assertIn('.kepub.epub', cell(finished, 'File type').text())
    check.assertEqual(cell(store, 'File type').text(), 'No extension')
    check.assertEqual(cell(finished, 'Reading status').text(), 'Finished · 100%')
    check.assertEqual(cell(edition_a, 'Reading status').text(), 'Unknown')
    check.assertEqual(cell(edition_a, 'ISBN').text(), edition_a.identifiers['isbn'])
    check.assertEqual(cell(edition_b, 'ISBN').text(), edition_b.identifiers['isbn'])

    select(store)
    select(edition_a)
    check.assertEqual(set(chooser.selected_keys()), {store.key, edition_a.key})
    check.assertTrue(chooser.review.isEnabled())
    select(finished)
    check.assertFalse(chooser.review.isEnabled())
    select(finished, False)
    check.assertTrue(chooser.review.isEnabled())
    select(side)
    select(edition_b)
    check.assertFalse(chooser.review.isEnabled())
    select(edition_b, False)
    check.assertTrue(chooser.review.isEnabled())

    chosen = chooser.selected_keys()
    text = confirmation_text(groups, chosen, reading)
    lines = text.splitlines()
    for copies in groups.values():
        for book in copies:
            i = next(i for i, line in enumerate(lines) if line.strip() == book.key)
            description = lines[i - 1].strip()
            check.assertTrue(description.startswith('Remove' if book.key in chosen else 'Keep'))
            check.assertIn(book.kind, description)
            if book.identifiers['isbn']:
                check.assertIn(book.identifiers['isbn'], description)
            if book.key in reading:
                check.assertIn(reading[book.key], description)

    confirm = confirmation_dialog(chooser, groups, chosen, reading)
    check.assertEqual(confirm.findChild(QPlainTextEdit).toPlainText(), text)
    cancel = confirm.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Cancel)
    check.assertTrue(cancel.isDefault())
    cancel.click()
    check.assertEqual(confirm.result(), QDialog.DialogCode.Rejected)
    chooser.reject()


if __name__ == '__main__':
    exercise_chooser()
