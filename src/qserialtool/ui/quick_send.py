"""窗口右侧常驻快捷发送面板。"""

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from qserialtool.domain import (
    MAX_QUICK_COMMAND_CHARS,
    MAX_QUICK_COMMAND_NAME_CHARS,
    MAX_QUICK_COMMANDS,
    QuickCommand,
    ValidationError,
)
from qserialtool.ui.icons import set_action_icon
from qserialtool.ui.quick_send_registry import QuickCommandRegistry
from qserialtool.ui.quick_send_row import QuickCommandList, QuickCommandRow
from qserialtool.ui.theme_manager import CONTROL_HEIGHT_PX, data_colors

_PANEL_WIDTH_PX = 320

__all__ = ["QuickCommandRegistry", "QuickSendPanel"]


class QuickSendPanel(QFrame):
    """窗口右侧常驻的全局快捷发送面板。"""

    send_requested = Signal(object)
    close_requested = Signal()

    def __init__(
        self,
        registry: QuickCommandRegistry,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._registry = registry
        self._commands: tuple[QuickCommand, ...] = ()
        self._rows: list[QuickCommandRow] = []
        self._connected = False
        self._editing_index: int | None = None
        self._editing_command: QuickCommand | None = None
        self._auto_scroll_direction = 0
        self.setObjectName("quickSendPanel")
        self.setFixedWidth(_PANEL_WIDTH_PX)
        self._build_ui()
        self._auto_scroll_timer = QTimer(self)
        self._auto_scroll_timer.setInterval(40)
        self._auto_scroll_timer.timeout.connect(self._auto_scroll_step)
        self._registry.changed.connect(self.set_commands)
        self.set_commands(self._registry.commands)

    def _build_ui(self) -> None:
        self._build_list()
        self._build_add_form()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 8)
        layout.setSpacing(6)
        layout.addLayout(self._build_header())
        layout.addWidget(self.empty_label)
        layout.addWidget(self.scroll, 1)
        layout.addWidget(self.error_label)
        layout.addLayout(self._name_row)
        layout.addLayout(self._content_row)
        layout.addLayout(self._format_row)
        self._refresh_layout()

    def _build_header(self) -> QHBoxLayout:
        self.title_label = QLabel("快捷发送", self)
        self.title_label.setObjectName("panelHeading")
        title_font = self.title_label.font()
        title_font.setBold(True)
        self.title_label.setFont(title_font)
        self.close_button = QToolButton(self)
        set_action_icon(self.close_button, "close")
        self.close_button.setToolTip("收起快捷发送面板")
        self.close_button.setAccessibleName("收起快捷发送面板")
        self.close_button.clicked.connect(self.close_requested.emit)
        header = QHBoxLayout()
        header.setSpacing(4)
        header.addWidget(self.title_label)
        header.addStretch(1)
        header.addWidget(self.close_button)
        return header

    def _build_list(self) -> None:
        self.empty_label = QLabel("暂无快捷命令，填写名称和内容后点击新增。", self)
        self.empty_label.setObjectName("quickSendHint")
        self.empty_label.setTextFormat(Qt.TextFormat.PlainText)
        self.empty_label.setWordWrap(True)
        self.command_list = QuickCommandList(self._rows, self)
        self.command_list.command_dropped.connect(self._move_command)
        self.command_list.auto_scroll_requested.connect(self._set_auto_scroll)
        self.scroll = QScrollArea(self)
        self.scroll.setObjectName("quickSendList")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.command_list)
        self.scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def _build_add_form(self) -> None:
        self.error_label = QLabel("", self)
        self.error_label.setTextFormat(Qt.TextFormat.PlainText)
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        self.name_edit = QLineEdit(self)
        self.name_edit.setPlaceholderText("名称，例如：重启设备")
        self.name_edit.setMaxLength(MAX_QUICK_COMMAND_NAME_CHARS)
        self.name_edit.setFixedHeight(CONTROL_HEIGHT_PX)
        self.name_edit.returnPressed.connect(self._submit_form)
        self.content_edit = QLineEdit(self)
        self.content_edit.setPlaceholderText("发送内容…")
        self.content_edit.setMaxLength(MAX_QUICK_COMMAND_CHARS)
        self.content_edit.setFixedHeight(CONTROL_HEIGHT_PX)
        self.content_edit.returnPressed.connect(self._submit_form)
        self._name_row = QHBoxLayout()
        self._name_row.setSpacing(6)
        self._name_row.addWidget(QLabel("名称", self))
        self._name_row.addWidget(self.name_edit, 1)
        self._content_row = QHBoxLayout()
        self._content_row.setSpacing(6)
        self._content_row.addWidget(QLabel("内容", self))
        self._content_row.addWidget(self.content_edit, 1)
        self.mode_combo = QComboBox(self)
        self.mode_combo.addItem("文本", "text")
        self.mode_combo.addItem("HEX", "hex")
        self.mode_combo.setFixedHeight(CONTROL_HEIGHT_PX)
        self.add_button = QPushButton("新增", self)
        self.add_button.setProperty("primary", True)
        self.add_button.setFixedHeight(CONTROL_HEIGHT_PX)
        self.add_button.clicked.connect(self._submit_form)
        self.cancel_button = QPushButton("取消", self)
        self.cancel_button.setFixedHeight(CONTROL_HEIGHT_PX)
        self.cancel_button.clicked.connect(self._cancel_edit)
        self.cancel_button.hide()
        self._format_row = QHBoxLayout()
        self._format_row.setSpacing(6)
        self._format_row.addWidget(QLabel("格式", self))
        self._format_row.addWidget(self.mode_combo)
        self._format_row.addStretch(1)
        self._format_row.addWidget(self.cancel_button)
        self._format_row.addWidget(self.add_button)

    def set_commands(self, commands: tuple[QuickCommand, ...]) -> None:
        """由注册表广播或初始化时更新列表，不反向触发修改信号。"""
        commands = tuple(commands)
        if commands == self._commands:
            return
        self._commands = commands
        if self._editing_command is not None:
            try:
                self._editing_index = commands.index(self._editing_command)
            except ValueError:
                self._cancel_edit()
        self._refresh_layout()

    def set_connected(self, connected: bool) -> None:
        """同步当前活动标签的连接状态到每一行发送按钮。"""
        self._connected = connected
        for row in self._rows:
            row.set_connected(connected)

    def set_default_mode(self, mode: str) -> None:
        """新增表单默认跟随当前活动标签的文本/HEX 格式。"""
        if self._editing_index is not None:
            return
        index = self.mode_combo.findData(mode)
        if index >= 0:
            self.mode_combo.setCurrentIndex(index)

    @property
    def commands(self) -> tuple[QuickCommand, ...]:
        """返回当前快捷命令快照。"""
        return self._commands

    def _set_auto_scroll(self, direction: int) -> None:
        self._auto_scroll_direction = direction
        if direction and not self._auto_scroll_timer.isActive():
            self._auto_scroll_timer.start()
        elif not direction:
            self._auto_scroll_timer.stop()

    def _auto_scroll_step(self) -> None:
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.value() + self._auto_scroll_direction * 20)

    def _refresh_layout(self) -> None:
        self._clear_rows()
        for index, command in enumerate(self._commands):
            row = QuickCommandRow(
                command,
                index,
                connected=self._connected,
                parent=self.command_list,
            )
            row.send_requested.connect(self.send_requested.emit)
            row.edit_requested.connect(self._start_edit)
            row.delete_requested.connect(self._remove_command)
            self.command_list.rows_layout.addWidget(row)
            self._rows.append(row)
        self.command_list.rows_layout.addStretch(1)
        has_commands = bool(self._commands)
        self.empty_label.setVisible(not has_commands)
        self.scroll.setVisible(has_commands)
        at_limit = len(self._commands) >= MAX_QUICK_COMMANDS and self._editing_index is None
        self.add_button.setEnabled(not at_limit)
        self.add_button.setToolTip(
            f"最多保存 {MAX_QUICK_COMMANDS} 条快捷命令。" if at_limit else ""
        )

    def _clear_rows(self) -> None:
        while self.command_list.rows_layout.count():
            item = self.command_list.rows_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._rows.clear()

    def _submit_form(self) -> None:
        if self._editing_index is None:
            self._add_command()
        else:
            self._save_edit()

    def _add_command(self) -> None:
        try:
            command = QuickCommand(
                name=self.name_edit.text().strip(),
                content=self.content_edit.text(),
                mode=self.mode_combo.currentData(),
            )
        except ValidationError as exc:
            self._show_error(exc.message)
            return
        if len(self._commands) >= MAX_QUICK_COMMANDS:
            self._show_error(f"最多保存 {MAX_QUICK_COMMANDS} 条快捷命令。")
            return
        if any(existing.name.casefold() == command.name.casefold() for existing in self._commands):
            self._show_error("该名称已存在。")
            return
        self._registry.replace((*self._commands, command))
        self.name_edit.clear()
        self.content_edit.clear()
        self._show_error("")
        self.name_edit.setFocus()

    def _start_edit(self, index: int) -> None:
        if not 0 <= index < len(self._commands):
            return
        command = self._commands[index]
        self._editing_index = index
        self._editing_command = command
        self.name_edit.setText(command.name)
        self.content_edit.setText(command.content)
        self.mode_combo.setCurrentIndex(self.mode_combo.findData(command.mode))
        self.add_button.setText("保存")
        self.add_button.setEnabled(True)
        self.add_button.setToolTip("")
        self.cancel_button.show()
        self._show_error("")
        self.name_edit.setFocus()
        self.name_edit.selectAll()

    def _save_edit(self) -> None:
        index = self._editing_index
        if index is None or not 0 <= index < len(self._commands):
            self._cancel_edit()
            return
        try:
            command = QuickCommand(
                name=self.name_edit.text().strip(),
                content=self.content_edit.text(),
                mode=self.mode_combo.currentData(),
            )
        except ValidationError as exc:
            self._show_error(exc.message)
            return
        if any(
            other_index != index and existing.name.casefold() == command.name.casefold()
            for other_index, existing in enumerate(self._commands)
        ):
            self._show_error("该名称已存在。")
            return
        commands = list(self._commands)
        commands[index] = command
        self._finish_edit()
        self._registry.replace(tuple(commands))

    def _cancel_edit(self) -> None:
        self._finish_edit()
        self._show_error("")

    def _finish_edit(self) -> None:
        self._editing_index = None
        self._editing_command = None
        self.name_edit.clear()
        self.content_edit.clear()
        self.add_button.setText("新增")
        self.cancel_button.hide()
        at_limit = len(self._commands) >= MAX_QUICK_COMMANDS
        self.add_button.setEnabled(not at_limit)
        self.add_button.setToolTip(
            f"最多保存 {MAX_QUICK_COMMANDS} 条快捷命令。" if at_limit else ""
        )
        self.name_edit.setFocus()

    def _remove_command(self, index: int) -> None:
        if not 0 <= index < len(self._commands):
            return
        if self._editing_index == index:
            self._cancel_edit()
        self._registry.replace(self._commands[:index] + self._commands[index + 1 :])
        self._show_error("")

    def _move_command(self, source: int, target: int) -> None:
        """把源索引命令移动到目标插入位置，并广播新顺序。"""
        if not 0 <= source < len(self._commands) or source == target:
            return
        commands = list(self._commands)
        command = commands.pop(source)
        if target > source:
            target -= 1
        target = max(0, min(target, len(commands)))
        if target == source:
            return
        commands.insert(target, command)
        self._registry.replace(tuple(commands))

    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setStyleSheet(f"color: {data_colors().error};" if message else "")
        self.error_label.setVisible(bool(message))
