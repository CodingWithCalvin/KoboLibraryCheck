import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


class HistoryDialogTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('calibre-debug'), 'requires calibre and Qt')
    def test_choose_and_review_exact_editions(self):
        with tempfile.TemporaryDirectory() as profile:
            env = dict(os.environ, CALIBRE_CONFIG_DIRECTORY=profile, QT_QPA_PLATFORM='offscreen')
            env.pop('CALIBRE_OVERRIDE_DATABASE_PATH', None)
            subprocess.run(['calibre-debug', '-e', str(Path(__file__).resolve())], env=env, check=True, timeout=45)


def exercise_dialog():
    from types import SimpleNamespace
    from calibre.gui2 import Application
    from qt.core import QDialog, QDialogButtonBox, QLabel, QTableWidget

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from src.compare import DeviceBook
    from src.history_dialog import HistoryChooser, history_confirmation

    app = Application([])
    check = unittest.TestCase()
    source = DeviceBook('Main memory: sample.kepub.epub', 'Sample', ('Author',), kind='Sideloaded')
    target = DeviceBook('Main memory: .kobo/kepub/a', 'Sample', ('Author',), kind='Kobo book',
                        identifiers={'isbn': '123'}, mime='application/x-kobo-epub+zip')
    third = DeviceBook('Card A: another.epub', 'Sample', ('Author',))
    other = (DeviceBook('Card A: first.epub', 'Other', ()), DeviceBook('Card A: second.epub', 'Other', ()))
    groups = {1: (source, target, third), 2: other}
    chooser = HistoryChooser(None, groups, {source.key: 'Finished · 100%', target.key: 'Unread'}, 1)
    chooser.show()
    app.processEvents()
    check.assertEqual(chooser.titles.currentData(), 1)
    check.assertIsNone(chooser.source_key())
    check.assertIsNone(chooser.target_key())
    check.assertFalse(chooser.preview.isEnabled())
    chooser.source.setCurrentIndex(chooser.source.findData(source.key))
    check.assertEqual(chooser.source_key(), source.key)
    check.assertEqual(chooser.target.findData(source.key), -1)
    check.assertIsNone(chooser.target_key())
    check.assertFalse(chooser.preview.isEnabled())
    chooser.target.setCurrentIndex(chooser.target.findData(target.key))
    check.assertTrue(chooser.preview.isEnabled())
    check.assertEqual(chooser.target_key(), target.key)
    check.assertIn('ISBN 123', chooser.target.currentText())
    check.assertIn('Finished · 100%', chooser.source.currentText())
    chooser.source.setCurrentIndex(chooser.source.findData(third.key))
    check.assertIsNone(chooser.target_key())
    chooser.titles.setCurrentIndex(chooser.titles.findData(2))
    check.assertIsNone(chooser.source_key())
    check.assertFalse(chooser.preview.isEnabled())

    before = SimpleNamespace(status=0, percent=0, last_read=None, first_time='true')
    after = SimpleNamespace(status=2, percent=100, last_read='2025-10-09T01:02:59Z', first_time='false')
    plan = SimpleNamespace(source_history=after, target_history=before)
    dialog = history_confirmation(chooser, source, target, plan)
    table = dialog.findChild(QTableWidget)
    check.assertEqual([[table.item(i, c).text() for c in range(3)] for i in range(4)], [
        ['Reading status', 'Unread', 'Finished'], ['Percent read', '0%', '100%'],
        ['Last-read timestamp', 'Not recorded', after.last_read], ['First-time reading', 'Yes', 'No']])
    labels = '\n'.join(label.text() for label in dialog.findChildren(QLabel))
    check.assertIn(source.key, labels)
    check.assertIn(target.key, labels)
    buttons = dialog.findChild(QDialogButtonBox)
    cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
    check.assertTrue(cancel.isDefault())
    cancel.click()
    check.assertEqual(dialog.result(), QDialog.DialogCode.Rejected)
    apply, = [b for b in buttons.buttons() if b.text() == 'Copy reading history']
    apply.click()
    check.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
    chooser.reject()


if __name__ == '__main__':
    exercise_dialog()
