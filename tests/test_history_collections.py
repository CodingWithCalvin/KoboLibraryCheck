"""Exercise calibre's device Collections column after copying Kobo reading history."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest


class HistoryCollectionsTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('calibre-debug'), 'requires calibre and Qt')
    def test_device_collection_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, CALIBRE_CONFIG_DIRECTORY=tmp, QT_QPA_PLATFORM='offscreen')
            env.pop('CALIBRE_OVERRIDE_DATABASE_PATH', None)
            subprocess.run(['calibre-debug', '-e', str(Path(__file__).resolve()), '--', tmp],
                           env=env, check=True, timeout=45)


def run_with_calibre(tmp):
    from calibre.devices.kobo.driver import KOBOTOUCH
    from calibre.gui2 import Application
    from calibre.gui2.library.models import DeviceBooksModel
    from qt.core import QTableView

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from src.history import HistoryPlan, ReadingHistory, refresh_history_collections

    app = Application([])

    class Cases(unittest.TestCase):
        def setUp(self):
            self.driver = KOBOTOUCH(None)
            self.target = self.book('Destination', ['OverDrive'], ['Travel'])
            self.source = self.book('Source', ['Read'], [])
            self.unrelated = self.book('Third', ['Closed'], ['Poetry'])
            views = []
            for books in ([self.source, self.unrelated], [self.target], []):
                view = QTableView()
                model = DeviceBooksModel(view)
                rows = self.driver.booklist_class(None, tmp, None)
                rows.extend(books)
                model.set_database(rows)
                view.setModel(model)
                views.append(view)
            self.gui = SimpleNamespace(memory_view=views[0], card_a_view=views[1], card_b_view=views[2],
                                       device_manager=SimpleNamespace(connected_device=self.driver), current_db=object(),
                                       booklists=lambda: tuple(v.model().db for v in views))
            self.target_model = views[1].model()

        def book(self, title, categories, shelves):
            book = self.driver.book_class(tmp, title + '.kepub.epub', title, 'Writer', size=10)
            book.contentID = 'edition-' + title
            book.kobo_collections = list(categories)
            book.current_shelves = list(shelves)
            book.device_collections = list(categories) + list(shelves)
            book.can_put_on_shelves = True
            return book

        def plan(self, status, previous):
            return HistoryPlan('Novels', 1, 'Main memory: ' + self.source.lpath, 'Card A: ' + self.target.lpath,
                               (self.source.contentID, self.target.contentID),
                               ReadingHistory(status, 0, None, 'false'), ReadingHistory(previous, 0, None, 'false'),
                               self.driver, self.gui.current_db, self.gui.booklists()[0], Path(tmp), (0, 0))

        def test_status_changes_refresh_active_filter_and_display(self):
            model = self.target_model
            model.search('collections:=Read')
            self.assertEqual(model.rowCount(), 0)
            refresh_history_collections(self.gui, self.plan(2, 0))
            self.assertEqual(model.rowCount(), 1)
            index = model.index(0, model.column_map.index('collections'))
            self.assertCountEqual(model.data(index).split(', '), ['Read', 'OverDrive', 'Travel'])
            self.assertCountEqual(self.target.kobo_collections, ['Read', 'OverDrive'])

            refresh_history_collections(self.gui, self.plan(1, 2))
            self.assertEqual(model.rowCount(), 0)
            self.assertCountEqual(self.target.device_collections, ['Im_Reading', 'OverDrive', 'Travel'])
            refresh_history_collections(self.gui, self.plan(3, 1))
            self.assertCountEqual(self.target.device_collections, ['Closed', 'OverDrive', 'Travel'])
            refresh_history_collections(self.gui, self.plan(0, 3))
            self.assertCountEqual(self.target.device_collections, ['OverDrive', 'Travel'])
            self.assertEqual(self.target.current_shelves, ['Travel'])
            self.assertEqual(self.source.device_collections, ['Read'])
            self.assertEqual(self.unrelated.device_collections, ['Closed', 'Poetry'])

        def test_real_shelf_named_read_survives_removing_finished_status(self):
            self.target.current_shelves.append('Read')
            self.target.kobo_collections.append('Read')
            self.target.device_collections.extend(['Read', 'Read'])
            refresh_history_collections(self.gui, self.plan(0, 2))
            self.assertCountEqual(self.target.device_collections, ['Read', 'OverDrive', 'Travel'])
            self.assertCountEqual(self.target.kobo_collections, ['OverDrive'])
            self.assertCountEqual(self.target.current_shelves, ['Read', 'Travel'])

        def test_ignores_a_new_device_or_different_content_at_same_path(self):
            plan = self.plan(2, 0)
            self.gui.device_manager.connected_device = object()
            refresh_history_collections(self.gui, plan)
            self.assertNotIn('Read', self.target.device_collections)
            self.gui.device_manager.connected_device = self.driver
            self.target.contentID = 'replacement'
            refresh_history_collections(self.gui, plan)
            self.assertNotIn('Read', self.target.device_collections)

    result = unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromTestCase(Cases))
    app.processEvents()
    if not result.wasSuccessful():
        raise SystemExit(1)


if __name__ == '__main__':
    run_with_calibre(sys.argv[-1])
