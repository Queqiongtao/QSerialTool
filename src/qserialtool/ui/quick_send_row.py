"""快捷命令行控件、拖动手柄和可接收拖放的列表容器。"""

from html import escape

from PySide6.QtCore import QMimeData, QPoint, Qt, Signal
from PySide6.QtGui import QDrag, QMouseEvent, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from qserialtool.domain import QuickCommand
from qserialtool.ui.icons import set_action_icon, svg_icon
from qserialtool.ui.theme_manager import CONTROL_HEIGHT_PX

QUICK_COMMAND_MIME = "application/x-qserialtool-quick-command"

_ROW_HEIGHT_PX = 34
_NAME_PREVIEW_CHARS = 10
_EDGE_SCROLL_MARGIN_PX = 24


class _DragHandle(QLabel):
    """行首拖动手柄；只在拖动距离达到系统阈值时启动拖放。"""

    drag_started = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setPixmap(svg_icon("grip").pixmap(12, 16))
        self.setFixedSize(14, CONTROL_HEIGHT_PX)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("按住拖动排序")
        self._press_position = QPoint()
        self._started = False

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_position = event.position().toPoint()
            self._started = False
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if (
            event.buttons() & Qt.MouseButton.LeftButton
            and not self._started
            and (event.position().toPoint() - self._press_position).manhattanLength()
            >= QApplication.startDragDistance()
        ):
            self._started = True
            self.drag_started.emit()
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._started = False
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().mouseReleaseEvent(event)


class QuickCommandRow(QWidget):
    """快捷命令列表中的一行：拖动、格式、名称、编辑、发送和删除。"""

    send_requested = Signal(object)
    edit_requested = Signal(int)
    delete_requested = Signal(int)

    def __init__(
        self,
        command: QuickCommand,
        index: int,
        *,
        connected: bool,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._command = command
        self._index = index
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self.drag_handle = _DragHandle(self)
        self.drag_handle.drag_started.connect(self._start_drag)
        badge = QLabel("HEX" if command.mode == "hex" else "文本", self)
        badge.setObjectName("quickModeBadge")
        badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge.setFixedWidth(38)
        badge.setFixedHeight(CONTROL_HEIGHT_PX)

        name_preview = command.name.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n")
        if len(name_preview) > _NAME_PREVIEW_CHARS:
            name_preview = name_preview[:_NAME_PREVIEW_CHARS] + "…"
        self.name_label = QLabel(name_preview, self)
        self.name_label.setTextFormat(Qt.TextFormat.PlainText)
        self.name_label.setToolTip(escape(f"名称：{command.name}\n内容：{command.content}"))
        name_font = self.name_label.font()
        name_font.setBold(True)
        self.name_label.setFont(name_font)
        self.name_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        self.edit_button = QToolButton(self)
        set_action_icon(self.edit_button, "edit")
        self.edit_button.setToolTip("编辑该快捷命令")
        self.edit_button.setAccessibleName("编辑快捷命令")
        self.edit_button.setFixedSize(24, CONTROL_HEIGHT_PX)
        self.edit_button.clicked.connect(lambda: self.edit_requested.emit(index))
        self.send_button = QPushButton("发送", self)
        set_action_icon(self.send_button, "send-neutral")
        self.send_button.setFixedHeight(CONTROL_HEIGHT_PX)
        self.send_button.clicked.connect(lambda: self.send_requested.emit(self._command))
        self.delete_button = QToolButton(self)
        set_action_icon(self.delete_button, "close")
        self.delete_button.setToolTip("删除该快捷命令")
        self.delete_button.setAccessibleName("删除快捷命令")
        self.delete_button.setFixedSize(24, CONTROL_HEIGHT_PX)
        self.delete_button.clicked.connect(lambda: self.delete_requested.emit(index))

        layout.addWidget(self.drag_handle)
        layout.addWidget(badge)
        layout.addWidget(self.name_label, 1)
        layout.addWidget(self.edit_button)
        layout.addWidget(self.send_button)
        layout.addWidget(self.delete_button)
        self.set_connected(connected)
        self.setFixedHeight(_ROW_HEIGHT_PX)

    def _start_drag(self) -> None:
        mime = QMimeData()
        mime.setData(QUICK_COMMAND_MIME, str(self._index).encode("ascii"))
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(self.grab())
        drag.setHotSpot(QPoint(self.width() // 2, self.height() // 2))
        drag.exec(Qt.DropAction.MoveAction)
        self.drag_handle.setCursor(Qt.CursorShape.OpenHandCursor)

    def set_connected(self, connected: bool) -> None:
        """未连接时只允许管理列表，不允许发送。"""
        self.send_button.setEnabled(connected)
        self.send_button.setToolTip(
            "发送该快捷命令" if connected else "串口未连接，无法发送快捷命令。"
        )


class QuickCommandList(QWidget):
    """可接收快捷命令拖放的列表容器。"""

    command_dropped = Signal(int, int)
    auto_scroll_requested = Signal(int)

    def __init__(
        self,
        rows: list[QuickCommandRow],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.rows = rows
        self.rows_layout = QVBoxLayout(self)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(4)
        self.setObjectName("quickSendRows")
        self.setAcceptDrops(True)
        self._drop_target: int | None = None
        self._drop_line_y: int | None = None

    def dragEnterEvent(self, event: object) -> None:
        if event.mimeData().hasFormat(QUICK_COMMAND_MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event: object) -> None:
        if not event.mimeData().hasFormat(QUICK_COMMAND_MIME):
            return
        event.acceptProposedAction()
        y = int(event.position().y())
        self._drop_target = self._target_index(y)
        self._drop_line_y = self._line_y(self._drop_target)
        self.update()
        self._emit_auto_scroll(y)

    def dragLeaveEvent(self, event: object) -> None:
        self._clear_drop_indicator()
        self.auto_scroll_requested.emit(0)

    def dropEvent(self, event: object) -> None:
        if not event.mimeData().hasFormat(QUICK_COMMAND_MIME):
            return
        source = self._source_index(event.mimeData())
        target = self._target_index(int(event.position().y()))
        self._clear_drop_indicator()
        self.auto_scroll_requested.emit(0)
        if source is not None:
            event.acceptProposedAction()
            self.command_dropped.emit(source, target)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)
        if self._drop_line_y is None:
            return
        painter = QPainter(self)
        painter.setPen(QPen(self.palette().highlight().color(), 2))
        painter.drawLine(8, self._drop_line_y, self.width() - 8, self._drop_line_y)

    def _target_index(self, y: int) -> int:
        for index, row in enumerate(self.rows):
            if y < row.geometry().center().y():
                return index
        return len(self.rows)

    def _line_y(self, target: int) -> int:
        if not self.rows:
            return 0
        if target >= len(self.rows):
            return self.rows[-1].geometry().bottom()
        return self.rows[target].geometry().top()

    @staticmethod
    def _source_index(mime: QMimeData) -> int | None:
        try:
            return int(bytes(mime.data(QUICK_COMMAND_MIME)).decode("ascii"))
        except (ValueError, UnicodeDecodeError):
            return None

    def _clear_drop_indicator(self) -> None:
        self._drop_target = None
        self._drop_line_y = None
        self.update()

    def _emit_auto_scroll(self, y: int) -> None:
        scroll = self._scroll_area()
        if scroll is None:
            self.auto_scroll_requested.emit(0)
            return
        viewport_y = self.mapTo(scroll.viewport(), QPoint(0, y)).y()
        if viewport_y < _EDGE_SCROLL_MARGIN_PX:
            self.auto_scroll_requested.emit(-1)
        elif viewport_y > scroll.viewport().height() - _EDGE_SCROLL_MARGIN_PX:
            self.auto_scroll_requested.emit(1)
        else:
            self.auto_scroll_requested.emit(0)

    def _scroll_area(self) -> QScrollArea | None:
        parent = self.parentWidget()
        while parent is not None:
            if isinstance(parent, QScrollArea):
                return parent
            parent = parent.parentWidget()
        return None
