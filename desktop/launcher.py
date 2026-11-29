from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox
from .client import asynchronously
from .widgets import box, label, button, combo, field, MUTED
from .visuals import FacultyRibbon
from portable import DATA
from networking import (connect_team_server, discover_team_servers, import_profile,
                        parse_team_address, read_profile, reconnect_team_server)


class TeamConnectionDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.profile = None
        self.busy = False
        self.setWindowTitle('Połącz z serwerem Rekrutacji PK')
        self.setMinimumWidth(520)
        layout = box(self, margins=26, spacing=12)
        layout.addWidget(label('Serwer w Twojej sieci', 24, bold=True))
        layout.addWidget(label('Połączcie oba komputery z tą samą siecią. Przy pierwszym połączeniu użyj kodu z panelu administratora serwera.', 13, MUTED, wrap=True))
        self.status = label('Wyszukiwanie serwerów PK…', 13, MUTED, wrap=True)
        self.status.setMinimumHeight(44)
        layout.addWidget(self.status)
        row = box(horizontal=True)
        self.servers = combo([])
        self.servers.setAccessibleName('Znaleziony serwer PK')
        row.addWidget(self.servers, 1)
        self.refresh = button('Szukaj ponownie', lambda: self._search(False), secondary=True)
        row.addWidget(self.refresh)
        layout.addLayout(row)
        self.address = field(layout, 'Adres ręczny (opcjonalnie)', placeholder='Adres IPv4 lub adres:port')
        self.address.setMaxLength(80)
        self.code = field(layout, 'Kod połączenia (przy pierwszym uruchomieniu)', placeholder='XXXX-XXXX-XXXX-XXXX')
        self.code.setMaxLength(40)
        actions = box(horizontal=True)
        actions.addStretch()
        actions.addWidget(button('Wróć', self.reject, secondary=True))
        self.connect = button('Połącz', self._connect)
        actions.addWidget(self.connect)
        layout.addLayout(actions)
        self.address.textChanged.connect(self._update_buttons)
        self.servers.currentIndexChanged.connect(self._update_buttons)
        self._update_buttons()
        QTimer.singleShot(0, self._search)

    def _update_buttons(self):
        self.refresh.setEnabled(not self.busy)
        self.connect.setEnabled(not self.busy and bool(self.address.text().strip() or self.servers.currentData()))

    def _start(self, message):
        self.busy = True
        self.status.setText(message)
        self._update_buttons()

    def _search(self, try_saved=True):
        self._start('Sprawdzanie zapamiętanego połączenia i wyszukiwanie serwerów PK…' if try_saved
                    else 'Wyszukiwanie serwerów PK…')

        def find():
            saved = reconnect_team_server() if try_saved else None
            return saved, [] if saved else discover_team_servers()

        asynchronously(find, self._found, self._failed)

    def _found(self, result):
        if not self.isVisible():
            return
        saved, servers = result
        if saved is not None:
            self._connected(saved)
            return
        self.servers.clear()
        for host, port in servers:
            self.servers.addItem(f'PK · {host}:{port}', (host, port))
        self.status.setText('Wybierz serwer PK.' if servers else
                            'Nie znaleziono serwera PK. Wpisz adres z panelu serwera lub ponów wyszukiwanie.')
        self.busy = False
        self._update_buttons()

    def _connect(self):
        try:
            address = self.address.text().strip()
            destination = parse_team_address(address) if address else self.servers.currentData()
        except ValueError as error:
            self._failed(str(error))
            return
        if destination is None:
            return
        code = self.code.text()
        self._start('Sprawdzanie certyfikatu serwera…')
        asynchronously(lambda: connect_team_server(*destination, code), self._connected, self._failed)

    def _connected(self, profile):
        if self.isVisible():
            self.profile = profile
            self.accept()

    def _failed(self, message):
        if self.isVisible():
            self.status.setText(message)
            self.busy = False
            self._update_buttons()


def choose_mode():
    dialog = QDialog()
    dialog.setWindowTitle('Rekrutacja PK • sposób uruchomienia')
    dialog.setMinimumWidth(620)
    layout = box(dialog, margins=30, spacing=16)
    layout.addWidget(label('Jak dziś pracujesz?', 28, bold=True))
    layout.addWidget(FacultyRibbon())
    layout.addWidget(label('Jedna baza, wspólne zgłoszenia i aktualny etap rekrutacji.', 14, MUTED, wrap=True))
    selected = {}
    def pick(mode, profile=None):
        selected.update(mode=mode, profile=profile)
        dialog.accept()
    layout.addWidget(button('Na tym komputerze', lambda: pick('local')))
    layout.addWidget(label('Samodzielna prezentacja. Serwer i baza uruchomią się automatycznie.', 12, MUTED, wrap=True))
    layout.addWidget(button('Uruchom serwer dla zespołu', lambda: pick('host'), secondary=True))
    layout.addWidget(label('Ten laptop przechowuje dane. Pozostaw go włączonego, gdy pracują inni.', 12, MUTED, wrap=True))
    def connect():
        connection = TeamConnectionDialog(dialog)
        if connection.exec():
            pick('client', connection.profile)
    layout.addWidget(button('Połącz z serwerem w sieci', connect, secondary=True))
    def import_connection():
        path, _ = QFileDialog.getOpenFileName(dialog, 'Plik połączenia od administratora', '', 'Połączenie (*.json)')
        if path:
            try:
                pick('client', import_profile(path))
            except (ValueError, KeyError, OSError) as error:
                QMessageBox.warning(dialog, 'Plik połączenia', str(error))
    layout.addWidget(button('Importuj plik połączenia', import_connection, secondary=True))
    saved = DATA / 'client/connection.json'
    try:
        legacy_profile = not read_profile(saved)[0]['institution']
    except (ValueError, OSError):
        legacy_profile = False
    if legacy_profile:
        def reconnect():
            try:
                pick('client', import_profile(saved))
            except (ValueError, OSError) as error:
                QMessageBox.warning(dialog, 'Połączenie', str(error))
        layout.addWidget(button('Połącz z ostatnio używanym serwerem', reconnect, secondary=True))
    layout.addWidget(label('Tryb zespołowy działa we wspólnej sieci Wi-Fi, LAN lub na hotspocie, który pozwala urządzeniom się komunikować.', 12, MUTED, wrap=True))
    dialog.exec()
    return selected
