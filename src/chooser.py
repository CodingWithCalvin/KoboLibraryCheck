from pathlib import PurePosixPath

from qt.core import (
    QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QLabel,
    QPlainTextEdit, QSize, QTableWidget, QTableWidgetItem, Qt, QVBoxLayout,
)

from .copies import copy_format, validate_selection


def format_labels(book):
    name = PurePosixPath(book.key.replace('\\', '/')).name
    suffix = PurePosixPath(name).suffix
    extension = suffix[1:].upper() if suffix else 'No extension'
    if name.casefold().endswith('.kepub.epub'):
        extension += ' (.kepub.epub)'
    catalog_format = {'application/x-kobo-epub+zip': 'Kobo EPUB',
                      'application/epub+zip': 'EPUB',
                      'application/pdf': 'PDF'}.get(book.mime, book.mime)
    return extension, catalog_format or copy_format(book)


def confirmation_text(groups, selected_keys, reading):
    selected = {b.key for b in validate_selection(groups, selected_keys)}
    lines = []
    for copies in groups.values():
        if not any(b.key in selected for b in copies):
            continue
        lines.append(copies[0].title)
        for book in copies:
            action = 'Remove' if book.key in selected else 'Keep'
            state = reading.get(book.key)
            isbn = book.identifiers.get('isbn')
            labels = [book.kind, *format_labels(book)]
            if state:
                labels.append(state)
            if isbn:
                labels.append('ISBN ' + isbn)
            lines.append(f'  {action} — {" · ".join(labels)}\n      {book.key}')
        lines.append('')
    return '\n'.join(lines).strip()


class CopyChooser(QDialog):
    def __init__(self, parent, groups, reading):
        super().__init__(parent)
        self.groups = groups
        self.setWindowTitle('Manage duplicate Kobo copies')
        self.resize(QSize(1160, 560).boundedTo(self.screen().availableGeometry().size() * 0.9))
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('Check the copies to remove from the Kobo. Leave at least one copy of each title.'))
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(['Remove', 'Title', 'Source', 'File type', 'Kobo format',
                                              'Reading status', 'ISBN', 'File on Kobo'])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for col, width in enumerate((70, 196, 110, 150, 95, 110, 112)):
            self.table.setColumnWidth(col, width)
        for copies in sorted(groups.values(), key=lambda g: (g[0].title.casefold(), g[0].key)):
            for book in copies:
                idx = self.table.rowCount()
                self.table.insertRow(idx)
                check = QTableWidgetItem()
                check.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
                check.setCheckState(Qt.CheckState.Unchecked)
                check.setData(Qt.ItemDataRole.UserRole, book.key)
                self.table.setItem(idx, 0, check)
                cells = (book.title, book.kind, *format_labels(book), reading.get(book.key, 'Unknown'),
                         book.identifiers.get('isbn') or '—', book.key)
                for col, value in enumerate(cells, 1):
                    item = QTableWidgetItem(value)
                    item.setToolTip(value)
                    self.table.setItem(idx, col, item)
        layout.addWidget(self.table, 1)
        footer = QHBoxLayout()
        layout.addLayout(footer)
        self.status = QLabel()
        footer.addWidget(self.status, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.review = buttons.addButton('Review removal…', QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        footer.addWidget(buttons)
        self.table.itemChanged.connect(self.check_selection)
        self.check_selection()

    def selected_keys(self):
        checks = (self.table.item(i, 0) for i in range(self.table.rowCount()))
        return tuple(c.data(Qt.ItemDataRole.UserRole) for c in checks if c.checkState() == Qt.CheckState.Checked)

    def check_selection(self):
        try:
            selected = validate_selection(self.groups, self.selected_keys())
        except ValueError as err:
            self.status.setText(str(err))
            self.review.setEnabled(False)
        else:
            self.status.setText(f'{len(selected)} selected')
            self.review.setEnabled(bool(selected))


def confirmation_dialog(parent, groups, keys, reading):
    dialog = QDialog(parent)
    dialog.setWindowTitle('Confirm removal from Kobo')
    dialog.resize(QSize(800, 410).boundedTo(parent.size()))
    layout = QVBoxLayout(dialog)
    message = QLabel('Calibre will remove these files from the Kobo. Reading progress, bookmarks and highlights '
                     'stored on the reader for the removed copies can be lost.')
    message.setWordWrap(True)
    layout.addWidget(message)
    details = QPlainTextEdit(confirmation_text(groups, keys, reading))
    details.setReadOnly(True)
    details.setAccessibleName('Copies to remove and copies to keep')
    layout.addWidget(details)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
    remove = buttons.addButton(f'Remove {len(keys)} from Kobo', QDialogButtonBox.ButtonRole.DestructiveRole)
    remove.setAutoDefault(False)
    remove.clicked.connect(dialog.accept)
    cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
    cancel.setDefault(True)
    cancel.setFocus()
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    return dialog
