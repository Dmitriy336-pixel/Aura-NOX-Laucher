"""Окно «Процессы игры» для карточки библиотеки (игровой хаб).

Игры из Steam, Epic и других лаунчеров запускаются через лаунчер, а у самой игры другое имя процесса. Здесь к карточке
привязывают дополнительные процессы: по ним хаб узнаёт, что игра запущена, закрывает её кнопкой «Закрыть игру», поднимает
приоритет и считает время. Если собственный .exe карточки нужен только для запуска (лаунчер или ярлык), его можно
отметить: тогда о работе игры говорят одни дополнительные процессы."""
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QVBoxLayout, QWidget

import perf_mode
from i18n import tr
from ui_kit import Switch, label


class GameProcessesDialog(QDialog):
    """game: словарь карточки из библиотеки; правится на месте. on_change() зовётся после каждой правки."""

    def __init__(self, master, game, on_change):
        super().__init__(master)
        from perf_window import Chip, FlowLayout   # здесь, а не вверху: perf_window сам импортирует этот модуль
        self.game, self.on_change = game, on_change
        self._Chip = Chip
        self.setWindowTitle(tr("Процессы игры"))
        self.setModal(True)
        self.setMinimumWidth(520)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.addWidget(label(game.get("name") or "", bold=True, size=16))
        lay.addWidget(label(tr("Игра из Steam, Epic или другого лаунчера запускается через него, а у самой игры другое "
                               "имя процесса. Добавь процесс игры: по нему хаб поймёт, что игра запущена, сможет её "
                               "закрыть и поднимет ей приоритет."), dim=True))
        lay.addWidget(label(tr("Запусти игру и выбери её в списке запущенных программ. Сам лаунчер (например "
                               "steam.exe) добавлять не нужно."), dim=True))

        lay.addWidget(label(tr("Основной файл: {v}", v=game.get("exe") or "—"), bold=True))
        self.only = Switch(tr("Он нужен только для запуска, игра работает под другим именем"))
        self.only.setChecked(bool(game.get("launcher_only")))
        self.only.toggled.connect(self.set_only)
        lay.addWidget(self.only)

        lay.addWidget(label(tr("Процессы игры"), bold=True))
        holder = QWidget()
        self.flow = FlowLayout(8, 8)
        holder.setLayout(self.flow)
        lay.addWidget(holder)
        self.fill()

        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        box.rejected.connect(self.reject)
        box.button(QDialogButtonBox.StandardButton.Close).setText(tr("Готово"))
        lay.addWidget(box)

    def extras(self):
        return [e for e in (self.game.get("extra") or []) if isinstance(e, str)]

    def fill(self):
        while self.flow.count():
            item = self.flow.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        for name in self.extras():
            chip = self._Chip(name)
            chip.removed.connect(lambda n=name: self.remove(n))
            self.flow.addWidget(chip)
            chip.show()
        add = self._Chip("+  " + tr("Добавить процесс"), add=True)
        add.clicked.connect(self.add)
        self.flow.addWidget(add)
        add.show()
        self.flow.invalidate()
        holder = self.flow.parentWidget()
        holder.updateGeometry()
        self.adjustSize()

    def set_only(self, value):
        self.game["launcher_only"] = bool(value)
        self.on_change()

    def add(self):
        from perf_window import ProcessPicker
        dialog = ProcessPicker(self, perf_mode.game_exes(self.game), hide_protected=True)
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.result_name:
            return
        name = perf_mode.normalize(dialog.result_name)
        if perf_mode.is_protected(name):
            return
        extra = self.extras()
        if name.lower() in (e.lower() for e in extra):
            return
        self.game["extra"] = extra + [name]   # новый список: не правим общий
        self.on_change()
        self.fill()

    def remove(self, name):
        self.game["extra"] = [e for e in self.extras() if e.lower() != name.lower()]
        if not self.game["extra"]:
            self.game["launcher_only"] = False   # без дополнительных процессов собственный .exe снова главный
            self.only.blockSignals(True)
            self.only.setChecked(False)
            self.only.blockSignals(False)
        self.on_change()
        self.fill()
