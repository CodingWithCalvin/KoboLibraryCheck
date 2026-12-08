from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from reading import reading_states


class ReadingStateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        folder = self.root / '.kobo'
        folder.mkdir()
        self.database = folder / 'KoboReader.sqlite'
        self.lists = ([], [], [])
        device = SimpleNamespace(_main_prefix=self.root)
        self.gui = SimpleNamespace(device_manager=SimpleNamespace(connected_device=device), booklists=lambda: self.lists)

    def add_copy(self, path, cid, labels=(), card=False):
        book = SimpleNamespace(lpath=path, contentID=cid, kobo_collections=labels, title='Identical title')
        self.lists[int(card)].append(book)
        return SimpleNamespace(key=f'{"Card A" if card else "Main memory"}: {path}')

    def create_db(self, statements):
        with closing(sqlite3.connect(self.database)) as conn:
            conn.executescript(statements)

    def test_statuses_belong_to_exact_copies_across_storages(self):
        a = self.add_copy('Books/a.epub', "file:///mnt/onboard/it's-a", ('Read',))
        b = self.add_copy('Books/a.epub', 'different', card=True)
        c = self.add_copy('.kobo/kepub/k', 'k')
        self.create_db("""
            CREATE TABLE content(ContentID TEXT, BookID TEXT, ReadStatus INTEGER, ___PercentRead REAL);
            INSERT INTO content VALUES ('file:///mnt/onboard/it''s-a', NULL, 2, 100);
            INSERT INTO content VALUES ('different', NULL, 0, 0);
            INSERT INTO content VALUES ('k', NULL, 1, 34);
            INSERT INTO content VALUES ('k', 'chapter', 2, 100);
        """)
        before = self.database.read_bytes()
        self.assertEqual(reading_states(self.gui, {4: (a, b, c)}),
                         {a.key: 'Finished · 100%', b.key: 'Unread', c.key: 'Reading · 34%'})
        self.assertEqual(self.database.read_bytes(), before)
        self.assertEqual(list(self.database.parent.iterdir()), [self.database])

    def test_old_database_without_percent_or_bookid(self):
        a = self.add_copy('a.epub', 'a')
        b = self.add_copy('b.epub', 'b')
        self.create_db("""
            CREATE TABLE content(ContentID TEXT, ReadStatus TEXT);
            INSERT INTO content VALUES ('a','1');
            INSERT INTO content VALUES ('b','3');
        """)
        self.assertEqual(reading_states(self.gui, {1:(a,b)}), {a.key:'Reading', b.key:'Closed'})

    def test_missing_and_uncheckpointed_catalogs_use_explicit_driver_status_only(self):
        a = self.add_copy('a.epub', 'a', ('Im_Reading',))
        b = self.add_copy('b.epub', 'b')
        for active_wal in (False, True):
            if active_wal:
                self.create_db("""
                    CREATE TABLE content(ContentID TEXT, ReadStatus INTEGER, ___PercentRead INTEGER);
                    INSERT INTO content VALUES ('a',2,100);
                    INSERT INTO content VALUES ('b',2,100);
                """)
                self.database.with_name('KoboReader.sqlite-wal').write_bytes(b'active')
            self.assertEqual(reading_states(self.gui, {1:(a,b)}), {a.key:'Reading'})
        self.assertFalse(self.database.with_name('KoboReader.sqlite-shm').exists())

    def test_no_reading_state_for_ambiguous_content_ids_or_catalog_rows(self):
        a = self.add_copy('a.epub','shared')
        self.add_copy('other.epub','shared')  # Same native content ID outside the requested group
        b = self.add_copy('b.epub','ambiguous')
        self.create_db("""
            CREATE TABLE content(ContentID TEXT, ReadStatus INTEGER);
            INSERT INTO content VALUES ('shared',2);
            INSERT INTO content VALUES ('ambiguous',1);
            INSERT INTO content VALUES ('ambiguous',2);
        """)
        self.assertEqual(reading_states(self.gui, {1:(a,b)}), {})

    def test_missing_or_invalid_progress_never_reports_a_fabricated_zero(self):
        a = self.add_copy('a.epub','a')
        b = self.add_copy('b.epub','b')
        self.create_db("""
            CREATE TABLE content(ContentID TEXT, ___PercentRead REAL);
            INSERT INTO content VALUES ('a',25.5);
            INSERT INTO content VALUES ('b',-5);
        """)
        self.assertEqual(reading_states(self.gui, {1:(a,b)}), {a.key:'25.5%'})
        self.gui.device_manager.connected_device = None
        self.assertEqual(reading_states(self.gui, {1:(a,b)}), {})


if __name__ == '__main__':
    unittest.main()
