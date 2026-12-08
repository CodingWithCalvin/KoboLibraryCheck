from calibre.gui2 import gprefs
from calibre.gui2.actions import InterfaceAction
from calibre.gui2.device import device_signals
from qt.core import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout,
    QHeaderView, QIcon, QLabel, QLineEdit, QMessageBox, QPixmap, QPlainTextEdit,
    QPushButton, QSize, QTableWidget, QTableWidgetItem, Qt, QTimer, QVBoxLayout,
)

from calibre_plugins.kobo_library_check.compare import compare
from calibre_plugins.kobo_library_check.inventory import InventoryError, saved_virtual_libraries, snapshot
from .chooser import CopyChooser, confirmation_dialog, format_labels
from .copies import duplicate_groups
from .history import HistoryError, prepare_history, queue_history
from .history_dialog import HistoryChooser, history_confirmation
from .reading import reading_states
from .removal import RemovalError, prepare_removal, queue_removal


class KoboLibraryCheckAction(InterfaceAction):
    name = 'Kobo Library Check'
    action_spec = (name, None, 'Compare the Kobo with a virtual library', None)

    def __init__(self, gui, site_customization):
        super().__init__(gui, site_customization)
        # calibre's interactive installer handles placement itself.
        if getattr(gui, 'bars_manager', None) is not None:
            gprefs['kobo_library_check_placed'] = True

    def genesis(self):
        self.report_dialog = None
        self.history_job = None
        image = 'images/library-check.png'
        pixmap = QPixmap()
        pixmap.loadFromData(self.load_resources([image])[image])
        self.qaction.setIcon(QIcon(pixmap))
        self.qaction.triggered.connect(self.open_report)
        if not gprefs.get('kobo_library_check_placed', False):
            with gprefs:
                if not any(self.name in (gprefs.get('action-layout-' + loc) or ()) for loc in self.all_locations):
                    for key in ('action-layout-toolbar', 'action-layout-toolbar-device'):
                        gprefs[key] = list(gprefs[key]) + [self.name]
                gprefs['kobo_library_check_placed'] = True

    def open_report(self):
        dialog = ComparisonDialog(self.gui, self)
        self.report_dialog = dialog
        dialog.setWindowIcon(self.qaction.icon())
        device_signals.device_connection_changed.connect(dialog.connection_changed)
        device_signals.device_metadata_available.connect(dialog.refresh)
        try:
            dialog.exec()
        finally:
            self.report_dialog = None
            device_signals.device_connection_changed.disconnect(dialog.connection_changed)
            device_signals.device_metadata_available.disconnect(dialog.refresh)
            dialog.deleteLater()

    def history_finished(self, job):
        self.history_job = None
        dialog = self.report_dialog
        if dialog is not None:
            dialog.refresh()
        if job.failed:
            self.gui.device_job_exception(job)
        else:
            message = 'Reading history copied to the destination on the Kobo.'
            if dialog is not None:
                dialog.operation_status.setText(message)
            self.gui.status_bar.show_message(message, 6000)


class ComparisonDialog(QDialog):
    def __init__(self, gui, action):
        super().__init__(gui)
        self.gui = gui
        self.action = action
        self.report = None
        self.device_by_key = {}
        self.groups = {}
        self.child_dialog = None
        self.removal_jobs = ()
        self.removal_timer = QTimer(self)
        self.removal_timer.setInterval(500)
        self.removal_timer.timeout.connect(self.check_removal)
        self.setWindowTitle('Kobo Library Check')
        self.resize(QSize(1160, 740).boundedTo(gui.screen().availableGeometry().size() * 0.9))
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        bar.addWidget(QLabel('Virtual library'))
        self.libraries = QComboBox()
        self.libraries.setAccessibleName('Virtual library')
        self.libraries.addItem('Choose a virtual library…', None)
        for name in saved_virtual_libraries(gui):
            self.libraries.addItem(name, name)
        active = gui.current_db.data.get_base_restriction_name()
        self.library_id = gui.current_db.new_api.library_id
        remembered = gprefs.get('kobo_library_check_choices', {}).get(self.library_id)
        for name in (active, remembered):
            if name and self.libraries.findData(name) > 0:
                self.libraries.setCurrentIndex(self.libraries.findData(name))
                break
        if self.libraries.count() == 2:
            self.libraries.setCurrentIndex(1)
        bar.addWidget(self.libraries, 1)
        refresh = QPushButton('Refresh')
        bar.addWidget(refresh)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.breakdown = QLabel()
        self.breakdown.setWordWrap(True)
        layout.addWidget(self.breakdown)

        tools = QHBoxLayout()
        layout.addLayout(tools)
        self.show = QComboBox()
        self.show.setAccessibleName('Results to show')
        tools.addWidget(self.show)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Find a title, author, or explanation…')
        self.search.setClearButtonEnabled(True)
        tools.addWidget(self.search, 1)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['Result', 'Title', 'Author', 'Explanation'])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for column, width in enumerate((155, 260, 160)):
            self.table.setColumnWidth(column, width)
        layout.addWidget(self.table, 1)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setAccessibleName('Selected book and device copies')
        self.details.setMaximumHeight(128)
        layout.addWidget(self.details)
        self.operation_status = QLabel()
        layout.addWidget(self.operation_status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.copy_history = buttons.addButton('Copy reading history…', QDialogButtonBox.ButtonRole.ActionRole)
        self.copy_history.clicked.connect(self.choose_history)
        self.manage = buttons.addButton('Manage duplicate copies…', QDialogButtonBox.ButtonRole.ActionRole)
        self.manage.clicked.connect(self.manage_copies)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.libraries.currentIndexChanged.connect(self.library_changed)
        refresh.clicked.connect(self.refresh)
        self.show.currentIndexChanged.connect(self.filter_rows)
        self.search.textChanged.connect(self.filter_rows)
        self.table.itemSelectionChanged.connect(self.show_details)
        self.refresh()

    def library_changed(self):
        self.refresh()
        if self.report is not None:
            choices = dict(gprefs.get('kobo_library_check_choices', {}))
            choices[self.library_id] = self.libraries.currentData()
            gprefs['kobo_library_check_choices'] = choices

    def refresh(self, *args):
        name = self.libraries.currentData()
        self.report = None
        self.device_by_key.clear()
        self.groups = {}
        self.breakdown.clear()
        self.operation_status.setText('Copying reading history to the Kobo…' if self.action.history_job else '')
        previous = self.show.currentData()
        self.show.blockSignals(True)
        self.show.clear()
        try:
            if not name:
                self.summary.setText('Choose a saved virtual library to compare.' if self.libraries.count() > 1
                                     else 'Create a virtual library in calibre, then reopen this comparison.')
                return
            library, selected, device = snapshot(self.gui, name)
            self.report = compare(library, selected, device)
            self.device_by_key = {book.key: book for book in device}
            self.groups = duplicate_groups(self.report, self.device_by_key)
            report = self.report
            delta = report.device_total - report.library_total
            self.summary.setText(f'{name}: {report.library_total}     •     Kobo device list: {report.device_total}'
                                 f'     •     Difference: {delta:+d}     •     In both: {report.matched_total}')
            different = [f'{category}: {count}' for category, count in report.counts.items()
                         if category != 'In both' and count]
            self.breakdown.setText('    ·    '.join(different) if different else 'Every book has one matching entry.')
            self.show.addItem(f'Differences ({sum(report.counts.values()) - report.matched_total})', 'differences')
            for category, count in report.counts.items():
                if count:
                    self.show.addItem(f'{category} ({count})', category)
            self.show.addItem('All results', 'all')
            idx = self.show.findData(previous) if previous else -1
            self.show.setCurrentIndex(max(idx, 0))
        except InventoryError as error:
            self.summary.setText(str(error))
        finally:
            self.show.blockSignals(False)
            self.show.setEnabled(self.report is not None)
            self.search.setEnabled(self.report is not None)
            self.update_copy_actions()
            self.filter_rows()

    def update_copy_actions(self):
        enabled = bool(self.groups) and not self.removal_jobs and self.action.history_job is None
        self.manage.setEnabled(enabled)
        self.copy_history.setEnabled(enabled)

    def filter_rows(self, *args):
        category = self.show.currentData()
        term = self.search.text().strip().casefold()
        self.table.setSortingEnabled(False)
        self.table.clearSelection()
        self.table.setCurrentCell(-1, -1)
        self.table.setRowCount(0)
        self.details.clear()
        self.details.setVisible(False)
        if self.report is None:
            return
        for result_index, row in enumerate(self.report.rows):
            if category == 'differences' and row.category == 'In both':
                continue
            if category not in ('differences', 'all', row.category):
                continue
            cells = (row.category, row.title, row.authors, row.detail)
            if term and not any(term in value.casefold() for value in cells):
                continue
            index = self.table.rowCount()
            self.table.insertRow(index)
            for col, value in enumerate(cells):
                cell = QTableWidgetItem(value)
                if col == 0:
                    cell.setData(Qt.ItemDataRole.UserRole, result_index)
                cell.setToolTip(value)
                self.table.setItem(index, col, cell)
        self.table.setSortingEnabled(True)
        if self.table.rowCount():
            self.details.setVisible(True)
            self.table.selectRow(0)

    def show_details(self):
        item = self.table.item(self.table.currentRow(), 0)
        if self.report is None or item is None or not item.isSelected():
            return
        row = self.report.rows[item.data(Qt.ItemDataRole.UserRole)]
        lines = [row.detail]
        if row.library_id is None:
            keys = [row.device_key] if row.device_key else []
        else:
            keys = [other.device_key for other in self.report.rows
                    if other.library_id == row.library_id and other.device_key]
        for key in keys:
            book = self.device_by_key[key]
            isbn = book.identifiers.get('isbn')
            extension, kobo_format = format_labels(book)
            lines.append(f'{book.kind} · {extension} · {kobo_format} — {key}' + (f'  (ISBN {isbn})' if isbn else ''))
        self.details.setPlainText('\n'.join(lines))

    def connection_changed(self, *args):
        if self.child_dialog is not None:
            self.child_dialog.reject()
        self.refresh()

    def run_child(self, child):
        self.child_dialog = child
        try:
            return child.exec() == QDialog.DialogCode.Accepted
        finally:
            self.child_dialog = None

    def choose_history(self):
        if not self.copy_history.isEnabled():
            return
        groups = self.groups
        devices = self.device_by_key.copy()
        selected = self.table.item(self.table.currentRow(), 0)
        preferred = self.report.rows[selected.data(Qt.ItemDataRole.UserRole)].library_id if selected else None
        chooser = HistoryChooser(self, groups, reading_states(self.gui, groups), preferred)
        try:
            if not self.run_child(chooser):
                return
            source, target = chooser.source_key(), chooser.target_key()
        finally:
            chooser.deleteLater()
        try:
            plan = prepare_history(self.gui, self.libraries.currentData(), source, target)
            confirm = history_confirmation(self, devices[source], devices[target], plan)
            try:
                if not self.run_child(confirm):
                    return
            finally:
                confirm.deleteLater()
            self.action.history_job = queue_history(self.gui, plan, self.action.history_finished)
        except HistoryError as err:
            QMessageBox.warning(self, 'Reading history could not be copied', str(err))
            self.refresh()
            return
        self.operation_status.setText('Copying reading history to the Kobo…')
        self.update_copy_actions()

    def manage_copies(self):
        if not self.manage.isEnabled():
            return
        groups = self.groups
        report = self.report
        reading = reading_states(self.gui, groups)
        chooser = CopyChooser(self, groups, reading)
        try:
            if not self.run_child(chooser):
                return
            keys = chooser.selected_keys()
        finally:
            chooser.deleteLater()
        selected = set(keys)
        rows = [r for r in report.rows if r.device_key in selected]
        try:
            plan = prepare_removal(self.gui, self.libraries.currentData(), rows)
            confirm = confirmation_dialog(self, groups, keys, reading)
            try:
                if not self.run_child(confirm):
                    return
            finally:
                confirm.deleteLater()
            self.removal_jobs = queue_removal(self.gui, plan)
        except (RemovalError, InventoryError) as err:
            QMessageBox.warning(self, 'Removal unavailable', str(err))
            self.refresh()
            return
        self.update_copy_actions()
        self.breakdown.setText('Calibre is removing the selected copies from the Kobo…')
        self.removal_timer.start()

    def check_removal(self):
        pending = self.gui.iactions['Remove Books'].delete_memory
        if any(not job.is_finished or job in pending for job in self.removal_jobs):
            return
        self.removal_jobs = ()
        self.removal_timer.stop()
        self.refresh()
