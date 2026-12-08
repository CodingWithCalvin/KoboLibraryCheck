import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class InventoryTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('calibre-debug'), 'requires calibre')
    def test_snapshot_in_calibre(self):
        # calibre caps library path lengths on Windows.
        parent = min((tempfile.gettempdir(), os.getcwd()), key=len) if os.name == 'nt' else None
        with tempfile.TemporaryDirectory(dir=parent) as tmp:
            env = dict(os.environ, CALIBRE_CONFIG_DIRECTORY=str(Path(tmp) / 'profile'))
            env.pop('CALIBRE_OVERRIDE_DATABASE_PATH', None)
            subprocess.run(['calibre-debug', '-e', str(Path(__file__).resolve()), '--', tmp],
                           check=True, env=env, timeout=45)


def exercise_adapter(tmp):
    from contextlib import closing
    from types import SimpleNamespace
    from calibre.devices.kobo.driver import KOBOTOUCH
    from calibre.devices.interface import BookList
    from calibre.ebooks.metadata.book.base import Metadata
    from calibre.library import db

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from src.inventory import InventoryError, saved_virtual_libraries, snapshot

    check = unittest.TestCase()
    library = Path(tmp) / 'lib'
    library.mkdir()
    with closing(db(str(library))) as legacy:
        cache = legacy.new_api
        first = cache.create_book_entry(Metadata('On the Kobo', ['First Author']))
        second = cache.create_book_entry(Metadata('A different book', ['Second Author']))
        legacy.data.refresh()
        cache.set_pref('virtual_libraries', {'Selected': 'marked:true', 'Other': 'title:different'})
        legacy.data.set_marked_ids({first})
        legacy.data.set_base_restriction('title:different')
        driver = object.__new__(KOBOTOUCH)
        main = driver.booklist_class(None, None, None)
        card = driver.booklist_class('carda', None, None)
        gui = SimpleNamespace(current_db=legacy, device_manager=SimpleNamespace(connected_device=driver),
                              booklists=lambda: (main, card, None))
        check.assertEqual(saved_virtual_libraries(gui), ['Other', 'Selected'])
        books, selected, device = snapshot(gui, 'Selected')
        check.assertEqual(selected, {first})
        check.assertEqual({book.id for book in books}, {first, second})
        check.assertEqual(device, [])

        def device_book(confirmed):
            return SimpleNamespace(lpath='same.epub', contentID='file:///same.epub', is_sideloaded=True,
                                   title='On the Kobo', uuid='', authors=['First Author'],
                                   application_id=first, in_library=confirmed, get_identifiers=lambda: {})

        main.append(device_book('AUTHOR'))
        card.append(device_book(None))
        _, _, copies = snapshot(gui, 'Selected')
        check.assertEqual([b.library_id for b in copies], [first, None])
        check.assertNotEqual(copies[0].key, copies[1].key)
        check.assertEqual(copies[0].kind, 'Sideloaded')
        check.assertEqual(legacy.data.get_base_restriction(), 'title:different')

        gui.booklists = lambda: (BookList(), None, None)
        with check.assertRaisesRegex(InventoryError, 'reading the Kobo'):
            snapshot(gui, 'Other')
        gui.device_manager.connected_device = None
        with check.assertRaisesRegex(InventoryError, 'Connect a Kobo'):
            snapshot(gui, 'Other')


if __name__ == '__main__':
    exercise_adapter(sys.argv[-1])
