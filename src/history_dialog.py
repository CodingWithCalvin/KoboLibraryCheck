from qt.core import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
    QHeaderView, QLabel, QSize, QTableWidget, QTableWidgetItem, Qt, QVBoxLayout,
)

from .chooser import format_labels
from .reading import STATUS


def _edition(book):
    extension, catalog_format = format_labels(book)
    parts = [book.kind, extension]
    if catalog_format != extension:
        parts.append(catalog_format)
    isbn = book.identifiers.get('isbn')
    if isbn:
        parts.append(f'ISBN {isbn}')
    return ' · '.join(parts)


def _label(text=''):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    label.setWordWrap(True)
    return label


class HistoryChooser(QDialog):
    def __init__(self, parent, groups, reading, preferred_library_id=None):
        super().__init__(parent)
        self.groups = groups
        self.reading = reading
        self.setWindowTitle('Copy reading history')
        self.resize(QSize(850, 360).boundedTo(self.screen().availableGeometry().size() * 0.9))
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.titles = QComboBox()
        self.titles.setAccessibleName('Book title')
        self.titles.addItem('Choose a book…', None)
        for library_id, copies in sorted(groups.items(), key=lambda pair: (pair[1][0].title.casefold(), pair[0])):
            book = copies[0]
            self.titles.addItem(f'{book.title} — {" & ".join(book.authors)} (#{library_id})', library_id)
        form.addRow('Title', self.titles)
        self.source = self._copy_combo('Copy from')
        self.target = self._copy_combo('Copy to')
        self.source_path = _label()
        self.target_path = _label()
        form.addRow('Copy from', self.source)
        form.addRow('', self.source_path)
        form.addRow('Copy to', self.target)
        form.addRow('', self.target_path)
        layout.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.preview = buttons.addButton('Preview changes…', QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.titles.currentIndexChanged.connect(self._title_changed)
        self.source.currentIndexChanged.connect(self._source_changed)
        self.target.currentIndexChanged.connect(self._target_changed)
        if preferred_library_id in groups:
            self.titles.setCurrentIndex(self.titles.findData(preferred_library_id))
        elif len(groups) == 1:
            self.titles.setCurrentIndex(1)
        else:
            self._title_changed()

    def _copy_combo(self, name):
        combo = QComboBox()
        combo.setAccessibleName(name)
        combo.setMinimumContentsLength(24)
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        return combo

    def _populate(self, combo, copies):
        combo.blockSignals(True)
        combo.clear()
        combo.addItem('Choose a copy…', None)
        for book in copies:
            status = self.reading.get(book.key) or 'Unknown reading status'
            combo.addItem(f'{_edition(book)} · {status} — {book.key}', book.key)
            combo.setItemData(combo.count() - 1, book.key, Qt.ItemDataRole.ToolTipRole)
        combo.setEnabled(combo.count() > 1)
        combo.blockSignals(False)

    def _title_changed(self):
        self._populate(self.source, self.groups.get(self.titles.currentData(), ()))
        self._source_changed()

    def _source_changed(self):
        key = self.source_key()
        copies = self.groups.get(self.titles.currentData(), ()) if key else ()
        self._populate(self.target, (book for book in copies if book.key != key))
        self.source_path.setText(key or '')
        self._target_changed()

    def _target_changed(self):
        key = self.target_key()
        self.target_path.setText(key or '')
        self.preview.setEnabled(bool(key and self.source_key() and key != self.source_key()))

    def source_key(self):
        return self.source.currentData()

    def target_key(self):
        return self.target.currentData()


def _display(value):
    return 'Not recorded' if value is None or value == '' else str(value)


def _history_values(history):
    first_time = str(history.first_time).strip().casefold()
    first_label = {'true': 'Yes', '1': 'Yes', 'false': 'No', '0': 'No'}.get(first_time, _display(history.first_time))
    return (STATUS.get(str(history.status), _display(history.status)),
            f'{history.percent}%' if history.percent is not None and history.percent != '' else 'Not recorded',
            _display(history.last_read), first_label)


def history_confirmation(parent, source_book, target_book, plan):
    dialog = QDialog(parent)
    dialog.setWindowTitle('Review reading history')
    dialog.resize(QSize(850, 470).boundedTo(dialog.screen().availableGeometry().size() * 0.9))
    layout = QVBoxLayout(dialog)
    form = QFormLayout()
    layout.addLayout(form)
    form.addRow('Copy from', _label(f'{source_book.title} · {_edition(source_book)}\n{source_book.key}'))
    form.addRow('Apply to', _label(f'{target_book.title} · {_edition(target_book)}\n{target_book.key}'))
    fields = ('Reading status', 'Percent read', 'Last-read timestamp', 'First-time reading')
    table = QTableWidget(len(fields), 3)
    table.setAccessibleName('Destination reading history before and after')
    table.setHorizontalHeaderLabels(['Field', 'Destination now', 'After copying'])
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    table.verticalHeader().hide()
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    for row, values in enumerate(zip(fields, _history_values(plan.target_history), _history_values(plan.source_history))):
        for col, value in enumerate(values):
            item = QTableWidgetItem(value)
            item.setToolTip(value)
            table.setItem(row, col, item)
    layout.addWidget(table, 1)
    layout.addWidget(_label('Both files stay on the Kobo. Chapter positions, bookmarks and highlights stay with their original copies.'))
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
    apply = buttons.addButton('Copy reading history', QDialogButtonBox.ButtonRole.AcceptRole)
    apply.setAutoDefault(False)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
    cancel.setDefault(True)
    cancel.setFocus()
    layout.addWidget(buttons)
    return dialog
