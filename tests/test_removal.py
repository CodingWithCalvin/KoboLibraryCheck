import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


class RemovalTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('calibre-debug'), 'requires calibre')
    def test_device_job_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, CALIBRE_CONFIG_DIRECTORY=str(Path(tmp) / 'profile'))
            env.pop('CALIBRE_OVERRIDE_DATABASE_PATH', None)
            subprocess.run(['calibre-debug', '-e', str(Path(__file__).resolve()), '--', tmp],
                           env=env, check=True, timeout=45)


def exercise(tmp):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from src import removal
    from src.compare import DeviceBook, LibraryBook, compare

    check = unittest.TestCase()
    root = Path(tmp) / 'reader'
    root.mkdir()
    card = Path(tmp) / 'card'
    card.mkdir()
    def book(storage, name):
        path = storage / name
        path.write_bytes(b'test fixture')
        return SimpleNamespace(path=str(path), lpath=name, contentID=name)

    first, second = book(root, 'first.epub'), book(card, 'second.epub')
    main = SimpleNamespace(db=[first], marked_for_deletion={}, mark_for_deletion=Mock(), deletion_done=Mock())
    card_model = SimpleNamespace(db=[second], marked_for_deletion={}, mark_for_deletion=Mock())
    empty = SimpleNamespace(db=[], marked_for_deletion={})
    device = SimpleNamespace(_main_prefix=str(root), _card_a_prefix=str(card), _card_b_prefix=None,
                             normalize_path=os.path.normpath, get_content_type_from_extension=lambda e: 6,
                             contentid_from_path=lambda p, t: os.path.basename(p), delete_books=Mock())
    jobs = []
    class SimulatedJob:
        failed = False

    def create_job(worker, finished, description, args):
        job = SimulatedJob()
        jobs.append((worker, finished, args, job))
        return job

    manager = SimpleNamespace(connected_device=device, create_job=create_job)
    memory = {}
    gui = SimpleNamespace(current_db=object(), device_manager=manager, booklists=lambda: (main.db, card_model.db, []),
                          memory_view=SimpleNamespace(model=lambda: main), card_a_view=SimpleNamespace(model=lambda: card_model),
                          card_b_view=SimpleNamespace(model=lambda: empty), iactions={'Remove Books': SimpleNamespace(delete_memory=memory)},
                          books_deleted=Mock())
    library = [LibraryBook(1, 'Title', ('Author',))]
    device_books = [DeviceBook('Main memory: first.epub', 'Title', ('Author',), 1),
                    DeviceBook('Card A: second.epub', 'Title', ('Author',), 1)]
    data = (library, {1}, device_books)
    rows = compare(*data).rows
    selected = next(row for row in rows if row.category == 'In both')
    survivor = next(row for row in rows if row.category == 'Extra device copy')
    target, keep = (first, second) if selected.device_key.startswith('Main') else (second, first)
    target_model, keep_model = (main, card_model) if target is first else (card_model, main)
    with patch.object(removal, 'snapshot', return_value=data), patch.object(removal, 'FunctionDispatcher', side_effect=lambda fn: fn):
        with check.assertRaises(removal.RemovalError):
            removal.prepare_removal(gui, 'Novels', rows)  # cannot select both copies
        keep_model.marked_for_deletion[object()] = [keep]
        with check.assertRaises(removal.RemovalError):
            removal.prepare_removal(gui, 'Novels', [selected])  # last other copy is pending
        keep_model.marked_for_deletion.clear()
        plan = removal.prepare_removal(gui, 'Novels', [selected])
        main.db = list(main.db)
        with check.assertRaises(removal.RemovalError):
            removal.queue_removal(gui, plan)  # reconnected while reviewing confirmation
        check.assertFalse(jobs)
        plan = removal.prepare_removal(gui, 'Novels', [selected])
        Path(target.path).write_bytes(b'replacement after confirmation')
        with check.assertRaises(removal.RemovalError):
            removal.queue_removal(gui, plan)
        plan = removal.prepare_removal(gui, 'Novels', [selected])
        [job] = removal.queue_removal(gui, plan)
        worker, finished, args, _ = jobs[-1]
        check.assertEqual(memory[job], ([target.path], target_model))
        target_model.mark_for_deletion.assert_called_once_with(job, [0], rows_are_ids=True)
        Path(keep.path).rename(keep.path + '.moved')
        with check.assertRaises(removal.RemovalError):
            worker(*args)  # surviving book disappeared after the device job was queued
        job.failed = True
        finished(job)
        check.assertNotIn(job, memory)
        device.delete_books.assert_not_called()
        Path(keep.path + '.moved').rename(keep.path)

        plan = removal.prepare_removal(gui, 'Novels', [selected])
        [job] = removal.queue_removal(gui, plan)
        worker, finished, args, _ = jobs[-1]
        manager.connected_device = object()
        with check.assertRaises(removal.RemovalError):
            worker(*args)
        device.delete_books.assert_not_called()
        manager.connected_device = device
        # The fake driver only ever opens paths inside these temporary roots.
        def delete_fixture(paths, end_session):
            check.assertTrue(end_session)
            check.assertEqual(paths, [target.path])
            Path(target.path).unlink()
        device.delete_books.side_effect = delete_fixture
        worker(*args)
        finished(job)
        check.assertTrue(Path(keep.path).is_file())
        check.assertFalse(Path(target.path).exists())
        gui.books_deleted.assert_called_with(job)
        check.assertNotIn(job, memory)


if __name__ == '__main__':
    exercise(sys.argv[-1])
