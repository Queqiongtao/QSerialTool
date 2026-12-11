"""测试右侧快捷发送面板、发送路由和全局状态。"""

from PySide6.QtCore import QMimeData, QPointF, Qt
from PySide6.QtGui import QDropEvent
from tests.fixtures.fakes import FakeClock, FakeTransport
from tests.fixtures.ui_helpers import (
    RecordingStore,
    build_window_with_store,
    connect_session,
    current_tab,
)

from qserialtool.application import SessionManager
from qserialtool.domain import AppConfig, PortInfo, QuickCommand
from qserialtool.ui import MainWindow
from qserialtool.ui.quick_send import QuickSendPanel
from qserialtool.ui.quick_send_row import QUICK_COMMAND_MIME


def _add_command(
    qtbot: object,
    panel: QuickSendPanel,
    name: str,
    content: str,
    mode: str = "text",
) -> None:
    panel.name_edit.setText(name)
    panel.content_edit.setText(content)
    panel.mode_combo.setCurrentIndex(panel.mode_combo.findData(mode))
    qtbot.mouseClick(panel.add_button, Qt.MouseButton.LeftButton)


def _send_row(qtbot: object, panel: QuickSendPanel, index: int) -> None:
    qtbot.mouseClick(panel._rows[index].send_button, Qt.MouseButton.LeftButton)


def _open_panel(qtbot: object, window: MainWindow) -> QuickSendPanel:
    if not window.quick_send_toggle_button.isChecked():
        qtbot.mouseClick(window.quick_send_toggle_button, Qt.MouseButton.LeftButton)
    panel = window.quick_send_panel
    assert panel is not None
    assert panel.isVisible() is True
    return panel


def _panel_window(
    qtbot: object,
    store: RecordingStore | None = None,
) -> tuple[MainWindow, RecordingStore, FakeTransport]:
    store = store or RecordingStore()
    transport = FakeTransport()
    window = build_window_with_store(qtbot, transport, store)
    return window, store, transport


def test_quick_send_panel_is_hidden_until_toggled_and_stays_open(qtbot: object) -> None:
    window, store, _transport = _panel_window(qtbot)
    tab = current_tab(window)

    try:
        assert window.quick_send_panel is None
        assert window.quick_send_toggle_button.isChecked() is False

        panel = _open_panel(qtbot, window)
        assert panel.isVisible() is True
        assert window.quick_send_toggle_button.isChecked() is True

        # 点击发送编辑器、切换视图都不会收起右侧面板。
        qtbot.mouseClick(tab.send_panel.editor, Qt.MouseButton.LeftButton)
        assert panel.isVisible() is True
        tab.set_view_mode("terminal", persist=False)
        assert panel.isVisible() is True

        window._save_timer.stop()
        window._save_config()
        assert store.saves[-1].quick_send_visible is True

        qtbot.mouseClick(panel.close_button, Qt.MouseButton.LeftButton)
        assert panel.isVisible() is False
        assert window.quick_send_toggle_button.isChecked() is False
    finally:
        window.close()


def test_quick_send_panel_adds_sends_text_and_hex(qtbot: object) -> None:
    window, _store, transport = _panel_window(qtbot)
    tab = current_tab(window)

    try:
        connect_session(qtbot, tab)
        panel = _open_panel(qtbot, window)

        _add_command(qtbot, panel, "重启设备", "AT+RESET")
        _add_command(qtbot, panel, "测试帧", "AA 55", "hex")
        assert panel.commands == (
            QuickCommand("重启设备", "AT+RESET"),
            QuickCommand("测试帧", "AA 55", "hex"),
        )
        assert len(panel._rows) == 2
        assert panel._rows[0].name_label.text() == "重启设备"
        assert "AT+RESET" in panel._rows[0].name_label.toolTip()

        tab.send_panel.newline_combo.setCurrentIndex(tab.send_panel.newline_combo.findData("crlf"))
        _send_row(qtbot, panel, 0)
        qtbot.waitUntil(lambda: transport.writes == [b"AT+RESET\r\n"], timeout=2000)

        _send_row(qtbot, panel, 1)
        qtbot.waitUntil(lambda: transport.writes[-1] == b"\xaa\x55", timeout=2000)
        assert tab.send_panel.history == ()
    finally:
        tab.controller.close(force=True)
        window.close()


def test_quick_send_panel_validates_and_deletes(qtbot: object) -> None:
    window, _store, _transport = _panel_window(qtbot)

    try:
        panel = _open_panel(qtbot, window)
        _add_command(qtbot, panel, "重启设备", "AT")
        _add_command(qtbot, panel, "重启设备", "OTHER")
        assert panel.error_label.text() == "该名称已存在。"
        assert panel.commands == (QuickCommand("重启设备", "AT"),)

        _add_command(qtbot, panel, "坏帧", "GG", "hex")
        assert "HEX" in panel.error_label.text()
        _add_command(qtbot, panel, "", "AT")
        assert "名称不能为空" in panel.error_label.text()
        _add_command(qtbot, panel, "空内容", "   ")
        assert "内容不能为空" in panel.error_label.text()

        qtbot.mouseClick(panel._rows[0].delete_button, Qt.MouseButton.LeftButton)
        assert panel.commands == ()
        assert panel.empty_label.isVisible() is True
    finally:
        window.close()


def test_quick_send_panel_edits_command(qtbot: object) -> None:
    window, _store, _transport = _panel_window(qtbot)

    try:
        panel = _open_panel(qtbot, window)
        _add_command(qtbot, panel, "重启设备", "AT")
        _add_command(qtbot, panel, "测试帧", "AA 55", "hex")

        qtbot.mouseClick(panel._rows[0].edit_button, Qt.MouseButton.LeftButton)
        assert panel.name_edit.text() == "重启设备"
        assert panel.content_edit.text() == "AT"
        assert panel.add_button.text() == "保存"
        assert panel.cancel_button.isVisible() is True

        panel.name_edit.setText("软重启")
        panel.content_edit.setText("AT+REBOOT")
        qtbot.mouseClick(panel.add_button, Qt.MouseButton.LeftButton)

        assert panel.commands == (
            QuickCommand("软重启", "AT+REBOOT"),
            QuickCommand("测试帧", "AA 55", "hex"),
        )
        assert panel._rows[0].name_label.text() == "软重启"
        assert "AT+REBOOT" in panel._rows[0].name_label.toolTip()
        assert panel.add_button.text() == "新增"
        assert panel.cancel_button.isVisible() is False
    finally:
        window.close()


def test_quick_send_panel_edit_validates_and_cancels(qtbot: object) -> None:
    window, _store, _transport = _panel_window(qtbot)

    try:
        panel = _open_panel(qtbot, window)
        _add_command(qtbot, panel, "重启设备", "AT")
        _add_command(qtbot, panel, "测试帧", "AA 55", "hex")

        qtbot.mouseClick(panel._rows[0].edit_button, Qt.MouseButton.LeftButton)
        panel.name_edit.setText("测试帧")
        qtbot.mouseClick(panel.add_button, Qt.MouseButton.LeftButton)
        assert panel.error_label.text() == "该名称已存在。"
        assert panel.add_button.text() == "保存"

        panel.name_edit.setText("重启设备")
        panel.content_edit.setText("GG")
        panel.mode_combo.setCurrentIndex(panel.mode_combo.findData("hex"))
        qtbot.mouseClick(panel.add_button, Qt.MouseButton.LeftButton)
        assert "HEX" in panel.error_label.text()

        qtbot.mouseClick(panel.cancel_button, Qt.MouseButton.LeftButton)
        assert panel.add_button.text() == "新增"
        assert panel.cancel_button.isVisible() is False
        assert panel.commands == (
            QuickCommand("重启设备", "AT"),
            QuickCommand("测试帧", "AA 55", "hex"),
        )
    finally:
        window.close()


def test_quick_send_panel_deleting_edited_command_cancels_edit(qtbot: object) -> None:
    window, _store, _transport = _panel_window(qtbot)

    try:
        panel = _open_panel(qtbot, window)
        _add_command(qtbot, panel, "重启设备", "AT")
        qtbot.mouseClick(panel._rows[0].edit_button, Qt.MouseButton.LeftButton)
        assert panel.add_button.text() == "保存"

        qtbot.mouseClick(panel._rows[0].delete_button, Qt.MouseButton.LeftButton)

        assert panel.commands == ()
        assert panel.add_button.text() == "新增"
        assert panel.cancel_button.isVisible() is False
        assert panel.name_edit.text() == ""
    finally:
        window.close()


def test_quick_send_panel_reorders_commands_and_persists(qtbot: object) -> None:
    window, store, _transport = _panel_window(qtbot)

    try:
        panel = _open_panel(qtbot, window)
        _add_command(qtbot, panel, "一", "AT")
        _add_command(qtbot, panel, "二", "AT2")
        _add_command(qtbot, panel, "三", "AT3")

        panel._move_command(0, 3)
        assert panel.commands == (
            QuickCommand("二", "AT2"),
            QuickCommand("三", "AT3"),
            QuickCommand("一", "AT"),
        )

        # 真实拖放事件：把末尾的“一”拖到列表顶部。
        mime = QMimeData()
        mime.setData(QUICK_COMMAND_MIME, b"2")
        event = QDropEvent(
            QPointF(10, 0),
            Qt.DropAction.MoveAction,
            mime,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        panel.command_list.dropEvent(event)
        assert panel.commands == (
            QuickCommand("一", "AT"),
            QuickCommand("二", "AT2"),
            QuickCommand("三", "AT3"),
        )

        window._save_timer.stop()
        window._save_config()
        assert store.saves[-1].quick_commands == panel.commands
    finally:
        window.close()


def test_quick_send_editing_follows_reorder(qtbot: object) -> None:
    window, _store, _transport = _panel_window(qtbot)

    try:
        panel = _open_panel(qtbot, window)
        _add_command(qtbot, panel, "一", "AT")
        _add_command(qtbot, panel, "二", "AT2")
        _add_command(qtbot, panel, "三", "AT3")
        qtbot.mouseClick(panel._rows[1].edit_button, Qt.MouseButton.LeftButton)
        assert panel.name_edit.text() == "二"

        panel._move_command(0, 3)
        assert panel.name_edit.text() == "二"
        assert panel._editing_index == 0

        panel.content_edit.setText("AT2-EDIT")
        qtbot.mouseClick(panel.add_button, Qt.MouseButton.LeftButton)
        assert panel.commands[0] == QuickCommand("二", "AT2-EDIT")
    finally:
        window.close()


def test_quick_send_panel_routes_to_active_tab(qtbot: object) -> None:
    transports = [FakeTransport(), FakeTransport()]
    calls = 0

    def transport_factory() -> FakeTransport:
        nonlocal calls
        transport = transports[calls]
        calls += 1
        return transport

    manager = SessionManager(transport_factory=transport_factory, clock=FakeClock())
    window = MainWindow(
        session_manager=manager,
        port_provider=lambda: (PortInfo(device="COM1"),),
        config_store=RecordingStore(),
    )
    qtbot.addWidget(window)
    window.show()
    first = current_tab(window)
    second = window.new_session()

    try:
        connect_session(qtbot, first)
        connect_session(qtbot, second)
        panel = _open_panel(qtbot, window)
        _add_command(qtbot, panel, "探测", "PING")

        assert window.tabs.currentWidget() is second
        _send_row(qtbot, panel, 0)
        qtbot.waitUntil(lambda: transports[1].writes == [b"PING\n"], timeout=2000)

        window.tabs.setCurrentWidget(first)
        _send_row(qtbot, panel, 0)
        qtbot.waitUntil(lambda: transports[0].writes == [b"PING\n"], timeout=2000)
    finally:
        first.controller.close(force=True)
        second.controller.close(force=True)
        window.close()


def test_quick_send_panel_disables_send_when_disconnected(qtbot: object) -> None:
    window, _store, _transport = _panel_window(qtbot)
    tab = current_tab(window)

    try:
        panel = _open_panel(qtbot, window)
        _add_command(qtbot, panel, "连接测试", "AT")
        assert panel._rows[0].send_button.isEnabled() is False

        connect_session(qtbot, tab)
        assert panel._rows[0].send_button.isEnabled() is True

        tab.set_view_mode("terminal", persist=False)
        assert panel._rows[0].send_button.isEnabled() is True
    finally:
        tab.controller.close(force=True)
        window.close()


def test_quick_send_visible_and_commands_restore_from_config(qtbot: object) -> None:
    config = AppConfig(
        schema_version=1,
        theme="system",
        window_geometry=None,
        window_state=None,
        active_session_index=0,
        sessions=(),
        quick_commands=(
            QuickCommand("重启设备", "AT"),
            QuickCommand("测试帧", "AA 55", "hex"),
        ),
        quick_send_visible=True,
    )
    manager = SessionManager(transport_factory=FakeTransport, clock=FakeClock())
    window = MainWindow(
        session_manager=manager,
        port_provider=lambda: (PortInfo(device="COM1"),),
        config_store=RecordingStore(),
        initial_config=config,
    )
    qtbot.addWidget(window)
    window.show()

    try:
        assert window.quick_send_panel.isVisible() is True
        assert window.quick_send_toggle_button.isChecked() is True
        assert window.quick_send_panel.commands == config.quick_commands
    finally:
        window.close()


def test_quick_send_panel_shares_commands_across_tabs(qtbot: object) -> None:
    window, _store, _transport = _panel_window(qtbot)
    first = current_tab(window)
    second = window.new_session()

    try:
        panel = _open_panel(qtbot, window)
        _add_command(qtbot, panel, "共享命令", "SHARED")

        assert window._quick_commands.commands == (QuickCommand("共享命令", "SHARED"),)
        assert panel.commands == (QuickCommand("共享命令", "SHARED"),)
        window.tabs.setCurrentWidget(first)
        assert panel.isVisible() is True
        assert panel.commands == (QuickCommand("共享命令", "SHARED"),)
        window.tabs.setCurrentWidget(second)
        assert panel.isVisible() is True
        assert panel.commands == (QuickCommand("共享命令", "SHARED"),)
    finally:
        window.close()
