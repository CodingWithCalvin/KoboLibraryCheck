"""Exercise reading-history writes using a disposable Kobo catalog and real transactions."""
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


class HistoryIntegrationTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('calibre-debug'), 'requires calibre')
    def test_history_transfers(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, CALIBRE_CONFIG_DIRECTORY=str(Path(tmp) / 'profile'))
            env.pop('CALIBRE_OVERRIDE_DATABASE_PATH', None)
            subprocess.run(['calibre-debug', '-e', str(Path(__file__).resolve()), '--', tmp],
                           env=env, check=True, timeout=60)


def run_with_calibre(tmp):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from calibre.devices.kobo.driver import KOBOTOUCH
    from src import history
    from src.compare import DeviceBook, LibraryBook

    class Cases(unittest.TestCase):
        original = ('2025-03-07T16:28:49.817Z', 2, 100, 'false')
        unread = ('2026-01-02T03:04:05Z', 0, 0, 'true')
        source_id = 'file:///mnt/onboard/Books/Novel.kepub.epub'
        target_id = 'store-edition'
        fields = 'DateLastRead, ReadStatus, ___PercentRead, FirstTimeReading'

        def setUp(self):
            reader = Path(self.enterContext(tempfile.TemporaryDirectory(dir=tmp)))
            (reader / '.kobo/kepub').mkdir(parents=True)
            (reader / 'Books').mkdir()
            self.db = reader / '.kobo/KoboReader.sqlite'
            with closing(sqlite3.connect(self.db)) as con, con:
                con.executescript('''
                    CREATE TABLE DbVersion(version INTEGER);
                    INSERT INTO DbVersion VALUES (170);
                    CREATE TABLE content(ContentID TEXT, BookID TEXT, DateLastRead TEXT, ReadStatus INTEGER,
                       ___PercentRead REAL, FirstTimeReading TEXT, ChapterIDBookmarked TEXT, ISBN TEXT, ___SyncTime TEXT);
                    CREATE TABLE Bookmark(VolumeID TEXT, Text TEXT);
                ''')
                for cid, values in ((self.source_id, self.original), (self.target_id, self.unread),
                                    ('unrelated', self.unread)):
                    con.execute('INSERT INTO content VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?)',
                                (cid, *values, 'chapter-' + cid, 'isbn-' + cid, 'sync-' + cid))
                    con.execute('INSERT INTO Bookmark VALUES (?, ?)', (cid, 'note-' + cid))
                con.execute('INSERT INTO content VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                            ('store-chapter', self.target_id, *self.unread, 'chapter-specific', None, 'chapter-sync'))

            self.device = object.__new__(KOBOTOUCH)
            self.device._main_prefix = str(reader) + os.sep
            self.device._card_a_prefix = self.device._card_b_prefix = None
            self.device.modify_database_check = Mock(return_value=True)
            if hasattr(self.device, 'database_transaction'):
                from calibre.devices.kobo.db import Database
                self.device.db_manager = Database(str(self.db))
            self.native = []
            self.copies = []
            for cid, rel, book_id in ((self.source_id, 'Books/Novel.kepub.epub', 1),
                                      (self.target_id, '.kobo/kepub/store-edition', 1),
                                      ('unrelated', '.kobo/kepub/unrelated', 2)):
                file = reader / rel
                file.write_bytes(cid.encode('utf-8'))
                self.native.append(SimpleNamespace(path=str(file), lpath=rel, contentID=cid, device_collections=[]))
                self.copies.append(DeviceBook('Main memory: ' + rel, 'Novel' if book_id == 1 else 'Other',
                                              ('An Author',), library_id=book_id))
            self.source, self.target, self.other = (b.key for b in self.copies)
            self.filenames = [Path(book.path) for book in self.native]
            self.library = [LibraryBook(1, 'Novel', ('An Author',)), LibraryBook(2, 'Other', ('An Author',))]
            self.manager = SimpleNamespace(connected_device=self.device, create_job=self.create_job)
            self.model = SimpleNamespace(db=self.native, marked_for_deletion={}, research=Mock())
            empty = SimpleNamespace(db=[], marked_for_deletion={})
            self.gui = SimpleNamespace(current_db=object(), device_manager=self.manager,
                                       memory_view=SimpleNamespace(model=lambda: self.model),
                                       card_a_view=SimpleNamespace(model=lambda: empty),
                                       card_b_view=SimpleNamespace(model=lambda: empty),
                                       booklists=lambda: (self.model.db, empty.db, empty.db))
            self.enterContext(patch.object(history, 'snapshot', return_value=(self.library, {1, 2}, self.copies)))
            self.enterContext(patch.object(history, 'FunctionDispatcher', side_effect=lambda fn: fn))
            self.finished = Mock()

        def create_job(self, worker, done, description, args=()):
            return SimpleNamespace(run=lambda: worker(*(args or ())), done=done, failed=False)

        def read(self, query, params=()):
            with closing(sqlite3.connect(self.db)) as con:
                return con.execute(query, params).fetchall()

        def write(self, query, params=()):
            with closing(sqlite3.connect(self.db)) as con, con:
                con.execute(query, params)

        def metadata(self, cid):
            return self.read('SELECT ' + self.fields + ' FROM content WHERE BookID IS NULL AND ContentID=?', (cid,))[0]

        def preview(self):
            return history.prepare_history(self.gui, 'Novels', self.source, self.target)

        def test_confirmed_copy_writes_only_destination_reading_fields(self):
            keep = 'SELECT ContentID, BookID, ChapterIDBookmarked, ISBN, ___SyncTime FROM content ORDER BY rowid'
            unchanged = self.read(keep)
            notes = self.read('SELECT * FROM Bookmark ORDER BY rowid')
            files = [f.read_bytes() for f in self.filenames]
            plan = self.preview()
            self.assertEqual(plan.source_history.last_read, self.original[0])
            self.assertEqual(plan.target_history.last_read, self.unread[0])
            job = history.queue_history(self.gui, plan, self.finished)
            self.assertEqual(self.metadata(self.target_id), self.unread)
            job.run()
            job.done(job)
            self.finished.assert_called_once_with(job)
            self.assertEqual(self.native[1].device_collections, ['Read'])
            self.model.research.assert_called_once_with()
            self.assertEqual(self.metadata(self.target_id), self.original)
            self.assertEqual(self.metadata(self.source_id), self.original)
            self.assertEqual(self.metadata('unrelated'), self.unread)
            self.assertEqual(self.read('SELECT ' + self.fields + ' FROM content WHERE BookID IS NOT NULL'), [self.unread])
            self.assertEqual(self.read(keep), unchanged)
            self.assertEqual(self.read('SELECT * FROM Bookmark ORDER BY rowid'), notes)
            self.assertEqual([f.read_bytes() for f in self.filenames], files)
            with self.assertRaises(history.HistoryError):
                self.preview()

        def test_only_distinct_copies_of_one_confirmed_book_are_eligible(self):
            for dest in (self.source, self.other, 'Main memory: missing'):
                with self.subTest(dest=dest), self.assertRaises(history.HistoryError):
                    history.prepare_history(self.gui, 'Novels', self.source, dest)
            self.assertEqual(self.metadata(self.target_id), self.unread)

        def test_fractional_in_progress_state_preserves_destination_chapter(self):
            self.write('UPDATE content SET ReadStatus=1, ___PercentRead=36.75 WHERE ContentID=?', (self.source_id,))
            previous_chapter = self.read('SELECT ChapterIDBookmarked FROM content WHERE ContentID=?', (self.target_id,))
            history.queue_history(self.gui, self.preview(), self.finished).run()
            self.assertEqual(self.metadata(self.target_id), (self.original[0], 1, 36.75, self.original[3]))
            self.assertEqual(self.read('SELECT ChapterIDBookmarked FROM content WHERE ContentID=?', (self.target_id,)),
                             previous_chapter)

        def test_missing_last_read_stays_missing(self):
            self.write('UPDATE content SET DateLastRead=NULL WHERE ContentID=?', (self.source_id,))
            plan = self.preview()
            self.assertIsNone(plan.source_history.last_read)
            history.queue_history(self.gui, plan, self.finished).run()
            self.assertEqual(self.metadata(self.target_id), (None, *self.original[1:]))

        def test_preview_uses_latest_wal_without_modifying_reader(self):
            with closing(sqlite3.connect(self.db)) as writer:
                self.assertEqual(writer.execute('PRAGMA journal_mode=wal').fetchone()[0], 'wal')
                writer.execute('PRAGMA wal_autocheckpoint=0')
                newer = '2025-10-11T22:33:44Z'
                writer.execute('UPDATE content SET DateLastRead=? WHERE ContentID=?', (newer, self.source_id))
                writer.commit()
                directory = self.db.parent
                before = {p.name: p.read_bytes() for p in directory.iterdir() if p.is_file()}
                self.assertTrue(before[self.db.name + '-wal'])
                self.assertEqual(self.preview().source_history.last_read, newer)
                self.assertEqual({p.name: p.read_bytes() for p in directory.iterdir() if p.is_file()}, before)

        def test_driver_rejects_writes(self):
            job = history.queue_history(self.gui, self.preview(), self.finished)
            self.device.modify_database_check.return_value = False
            with self.assertRaises(history.HistoryError):
                job.run()
            job.failed = True
            job.done(job)
            self.finished.assert_called_once_with(job)
            self.model.research.assert_not_called()
            self.assertEqual(self.native[1].device_collections, [])
            self.assertEqual(self.metadata(self.target_id), self.unread)

        def test_changed_source_and_destination_rejected_after_preview(self):
            for cid in (self.source_id, self.target_id):
                with self.subTest(cid=cid):
                    old = self.metadata(cid)
                    plan = self.preview()
                    self.write('UPDATE content SET DateLastRead=? WHERE ContentID=?', ('2026-01-03T00:00:00Z', cid))
                    with self.assertRaises(history.HistoryError):
                        history.queue_history(self.gui, plan, self.finished).run()
                    self.assertEqual(self.metadata(self.target_id)[1:], self.unread[1:])
                    self.write('UPDATE content SET DateLastRead=? WHERE ContentID=?', (old[0], cid))

        def test_changed_target_while_job_queued(self):
            job = history.queue_history(self.gui, self.preview(), self.finished)
            self.write('UPDATE content SET ___PercentRead=? WHERE ContentID=?', (17, self.target_id))
            with self.assertRaises(history.HistoryError):
                job.run()
            self.assertEqual(self.metadata(self.target_id), (self.unread[0], 0, 17, self.unread[3]))

        def test_changed_device_session(self):
            plan = self.preview()
            self.model.db = list(self.model.db)
            with self.assertRaises(history.HistoryError):
                history.queue_history(self.gui, plan, self.finished).run()
            job = history.queue_history(self.gui, self.preview(), self.finished)
            self.manager.connected_device = None
            with self.assertRaises(history.HistoryError):
                job.run()
            self.assertEqual(self.metadata(self.target_id), self.unread)

        def test_readback_verification_rolls_back_unexpected_db_update(self):
            self.write("""CREATE TRIGGER alter_copied_percent AFTER UPDATE OF DateLastRead ON content
                          BEGIN UPDATE content SET ___PercentRead=83 WHERE rowid=NEW.rowid; END""")
            job = history.queue_history(self.gui, self.preview(), self.finished)
            with self.assertRaises(history.HistoryError):
                job.run()
            self.assertEqual(self.metadata(self.target_id), self.unread)

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Cases)
    if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
        raise SystemExit(1)


if __name__ == '__main__':
    run_with_calibre(sys.argv[-1])
