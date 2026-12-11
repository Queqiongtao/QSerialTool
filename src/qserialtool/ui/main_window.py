"""QSerialTool 主窗口。"""

import logging
from collections.abc import Callable
from time import monotonic

from PySide6.QtCore import QByteArray, QEvent, QObject, QPoint, QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QContextMenuEvent, QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QTabWidget,
    QWidget,
)

from qserialtool import __version__
from qserialtool.application import MAX_SESSION_TITLE_LENGTH, SessionManager
from qserialtool.domain import (
    CONFIG_SCHEMA_VERSION,
    DEFAULT_RECEIVE_BUFFER_BYTES,
    AppConfig,
    ConfigIOError,
    ConfigStore,
    DomainError,
    PortInfo,
    QuickCommand,
    SerialConfig,
    SessionPreferences,
    SessionState,
    Theme,
)
from qserialtool.ui.about_dialog import AboutDialog
from qserialtool.ui.app_icon import app_icon
from qserialtool.ui.empty_state import NEW_SESSION_HREF, build_empty_state, refresh_empty_state
from qserialtool.ui.help_window import HelpWindow
from qserialtool.ui.icons import state_icon, svg_icon
from qserialtool.ui.main_actions import (
    MainActionCallbacks,
    apply_data_font_size,
    build_main_actions,
    next_font_size,
    refresh_session_tabs,
    show_and_raise,
)
from qserialtool.ui.qt_bridge import QtSessionBridge
from qserialtool.ui.quick_send import QuickCommandRegistry, QuickSendPanel
from qserialtool.ui.session_tab import _SIDEBAR_DEFAULT_WIDTH, SessionTab
from qserialtool.ui.tab_bar import SessionTabBar
from qserialtool.ui.theme_manager import apply_theme, resolved_theme
from qserialtool.ui.window_chrome import (
    WindowButtons,
    apply_window_theme,
    enable_custom_title_bar,
    enable_linux_custom_title_bar,
    handle_native_event,
    keep_window_hidden,
    uses_custom_title_bar,
    uses_native_chrome,
)

logger = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    """管理多标签会话的顶层窗口。"""

    def __init__(
        self,
        *,
        session_manager: SessionManager,
        port_provider: Callable[[], tuple[PortInfo, ...]],
        config_store: ConfigStore | None = None,
        initial_config: AppConfig | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._session_manager = session_manager
        self._port_provider = port_provider
        self._config_store = config_store
        self._last_saved: AppConfig | None = None
        self._session_counter = 0
        self._theme: Theme = initial_config.theme if initial_config is not None else "system"
        self._data_font_size = initial_config.data_font_size if initial_config is not None else 0
        self._receive_buffer_bytes = (
            initial_config.receive_buffer_bytes
            if initial_config is not None
            else DEFAULT_RECEIVE_BUFFER_BYTES
        )
        self._session_manager.set_receive_buffer_bytes(self._receive_buffer_bytes)
        self._sidebar_visible = initial_config.sidebar_visible if initial_config else True
        self._sidebar_width = (
            initial_config.sidebar_width if initial_config else _SIDEBAR_DEFAULT_WIDTH
        )
        self._content_splitter_state = (
            initial_config.content_splitter_state if initial_config else None
        )
        self._quick_commands = QuickCommandRegistry(
            initial_config.quick_commands if initial_config is not None else (),
            self,
        )
        self._quick_commands.changed.connect(self._on_quick_commands_changed)
        self._quick_send_visible = (
            initial_config.quick_send_visible if initial_config is not None else False
        )
        self._help_window: HelpWindow | None = None
        self._about_dialog: AboutDialog | None = None
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(500)
        self._save_timer.timeout.connect(self._save_config)
        self._shutdown_started = False
        self._shutdown_complete = False
        self._shutdown_deadline = 0.0
        self._shutdown_timer = QTimer(self)
        self._shutdown_timer.setInterval(50)
        self._shutdown_timer.timeout.connect(self._poll_shutdown)
        self._build_central_area()
        self.setWindowTitle(f"QSerialTool {__version__}")
        self.setWindowIcon(app_icon())
        self._setup_window_chrome()
        self._build_actions()
        self._restore_or_create_sessions(initial_config)
        self._sync_empty_state()

    def _build_central_area(self) -> None:
        """构造标签内容和右侧快捷发送面板的组合区域。"""
        self.tabs = QTabWidget()
        self.tab_bar = SessionTabBar(self.tabs)
        self.tabs.setTabBar(self.tab_bar)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self._close_tab)
        self.tabs.installEventFilter(self)
        self._empty_state = build_empty_state(self.tabs)
        self._empty_state.linkActivated.connect(self._on_empty_state_link)
        self.quick_send_panel: QuickSendPanel | None = None
        self.central_widget = QWidget(self)
        self._central_layout = QHBoxLayout(self.central_widget)
        self._central_layout.setContentsMargins(0, 0, 0, 0)
        self._central_layout.setSpacing(0)
        self._central_layout.addWidget(self.tabs, 1)
        self.setCentralWidget(self.central_widget)
        if self._quick_send_visible:
            self._ensure_quick_send_panel()

    def _ensure_quick_send_panel(self) -> QuickSendPanel:
        """按需创建右侧面板；默认收起时不增加启动和主题切换成本。"""
        if self.quick_send_panel is None:
            panel = QuickSendPanel(self._quick_commands, self)
            panel.send_requested.connect(self._send_quick_command)
            panel.close_requested.connect(self._hide_quick_send_panel)
            self._central_layout.addWidget(panel)
            self.quick_send_panel = panel
            self._sync_quick_send_state()
            tab = self.tabs.currentWidget()
            if isinstance(tab, SessionTab):
                panel.set_default_mode(tab.send_panel.send_mode)
        return self.quick_send_panel

    def _setup_window_chrome(self) -> None:
        self.resize(1180, 760)
        # 默认几何一确定就原生隐藏：部分启动路径上窗口会在构造中途被提前显示，
        # 保持隐藏直到应用主动 show()，避免闪现默认尺寸的小窗口（见 window_chrome）。
        keep_window_hidden(self)
        self.setMinimumSize(900, 600)
        self.window_buttons: WindowButtons | None = None
        if uses_custom_title_bar():
            self.window_buttons = WindowButtons(self)
        if uses_native_chrome():
            enable_custom_title_bar(self)
        elif uses_custom_title_bar():
            enable_linux_custom_title_bar(self)
        # 去标题栏与恢复几何之前再压一次可见性：若提前显示发生在
        # setMinimumSize/WindowButtons 期间，这里能立刻隐藏，避免连同
        # 系统标题栏一起露出（见 window_chrome.keep_window_hidden）。
        keep_window_hidden(self)

    def _build_actions(self) -> None:
        actions = build_main_actions(
            self,
            self.tabs,
            theme=self._theme,
            data_font_size=self._data_font_size,
            receive_buffer_bytes=self._receive_buffer_bytes,
            window_buttons=self.window_buttons,
            callbacks=MainActionCallbacks(
                new_session=self._new_session,
                close_current=lambda: self._close_tab(self.tabs.currentIndex()),
                clear_current=self._clear_current_receive,
                zoom_font=self._zoom_font,
                reset_font_size=self._reset_font_size,
                show_help=self._show_help,
                show_about=self._show_about,
                font_size_changed=self._font_size_changed,
                theme_changed=self._theme_changed,
                receive_buffer_changed=self._receive_buffer_changed,
            ),
        )
        self.main_menu = actions.main_menu
        self.menu_button = actions.menu_button
        self.sidebar_toggle_button = actions.sidebar_button
        self.view_toggle_button = actions.view_button
        self.quick_send_toggle_button = actions.quick_send_button
        self.sidebar_toggle_button.toggled.connect(self._on_sidebar_button_toggled)
        self.view_toggle_button.toggled.connect(self._on_view_button_toggled)
        self.quick_send_toggle_button.toggled.connect(self._on_quick_send_toggled)
        self.tabs.currentChanged.connect(self._on_current_tab_changed)
        self.theme_menu = actions.theme_menu
        self.theme_actions = actions.theme_actions
        self.new_tab_button = self.tab_bar.new_tab_button
        self.tab_bar.new_tab_requested.connect(self._new_session)
        self.font_menu = actions.font_menu
        self.font_size_actions = actions.font_size_actions
        self.receive_buffer_menu = actions.receive_buffer_menu
        self.receive_buffer_actions = actions.receive_buffer_actions
        self.font_zoom_in_action = actions.font_zoom_in_action
        self.font_zoom_out_action = actions.font_zoom_out_action
        self.font_reset_action = actions.font_reset_action
        self.help_action = actions.help_action
        self.about_action = actions.about_action
        self.clear_action = actions.clear_action
        self._header_tools = actions.header_tools

    def _show_help(self) -> None:
        """打开或前置使用帮助窗口。"""
        self._help_window = show_and_raise(self._help_window, lambda: HelpWindow(self))

    def _show_about(self) -> None:
        """打开或前置关于对话框。"""
        self._about_dialog = show_and_raise(self._about_dialog, lambda: AboutDialog(self))

    def _new_session(self, _checked: bool = False) -> None:
        """标签栏“+”与“☰”菜单的零参数入口；信号附带的布尔状态在此吞掉。"""
        self.new_session()

    def _restore_or_create_sessions(self, config: AppConfig | None) -> None:
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, self._theme)
        self._sync_window_chrome()
        if config is None or not config.sessions:
            self.new_session()
            return
        if config.window_geometry:
            self.restoreGeometry(QByteArray.fromBase64(config.window_geometry.encode("ascii")))
        if config.window_state:
            self.restoreState(QByteArray.fromBase64(config.window_state.encode("ascii")))
        for preferences in config.sessions:
            self.new_session(preferences)
        self.tabs.setCurrentIndex(config.active_session_index)

    def new_session(self, preferences: SessionPreferences | None = None) -> SessionTab:
        """创建并激活新的断开状态会话。"""
        self._session_counter += 1
        config = preferences.config if preferences is not None else SerialConfig(port="")
        title = preferences.title if preferences is not None else f"会话 {self._session_counter}"
        bridge = QtSessionBridge()
        controller = self._session_manager.create_session(
            config=config,
            title=title,
            on_snapshot=bridge.publish_snapshot,
            on_record=bridge.publish_record,
        )
        if preferences is not None:
            controller.update_log_preferences(
                enabled=preferences.auto_log_enabled,
                log_format=preferences.auto_log_format,
                directory=preferences.auto_log_directory,
            )
        tab = SessionTab(
            controller=controller,
            bridge=bridge,
            port_provider=self._port_provider,
            preferences=preferences,
        )
        current_tab = self.tabs.currentWidget()
        if isinstance(current_tab, SessionTab):
            layout_state = current_tab.layout_state()
        else:
            layout_state = (
                self._sidebar_visible,
                self._sidebar_width,
                self._content_splitter_state,
            )
        tab.apply_layout_state(
            visible=layout_state[0],
            width=layout_state[1],
            content_splitter_state=layout_state[2],
        )
        tab.font_zoom_requested.connect(self._zoom_font)
        tab.preferences_changed.connect(self._schedule_save)
        index = self.tabs.addTab(tab, controller.title)
        self.tabs.setTabToolTip(index, controller.title)
        # 初始快照在 SessionTab 构造时已经发出，此时先按控制器状态补一次图标。
        self.tabs.setTabIcon(index, state_icon(controller.state))
        tab.title_changed.connect(
            lambda title, widget=tab: self._on_tab_title_changed(widget, title)
        )
        tab.state_changed.connect(
            lambda state, widget=tab: self._on_tab_state_changed(widget, state)
        )
        tab.sidebar_visibility_changed.connect(
            lambda visible, widget=tab: self._on_tab_sidebar_visibility(widget, visible)
        )
        tab.view_mode_changed.connect(lambda mode, widget=tab: self._on_tab_view_mode(widget, mode))
        self.tabs.setCurrentIndex(index)
        # 全局样式表会在挂载时重新 polish 控件并覆盖之前设置的字体，必须在其后重新应用。
        tab.set_data_font_size(self._data_font_size)
        self._sync_empty_state()
        self._sync_header_buttons()
        self._schedule_save()
        return tab

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """标签栏上处理双击重命名与右键菜单；标签控件尺寸变化时跟随摆放空态引导。"""
        bar = self.tabs.tabBar()
        if watched is bar:
            if isinstance(event, QMouseEvent) and event.button() is Qt.MouseButton.LeftButton:
                if event.type() is QEvent.Type.MouseButtonDblClick:
                    index = bar.tabAt(event.position().toPoint())
                    if index >= 0:
                        self._prompt_rename(index)
                        return True
            elif isinstance(event, QContextMenuEvent):
                index = bar.tabAt(event.pos())
                if index >= 0:
                    self.tabs.setCurrentIndex(index)
                    self._show_tab_menu(index, event.globalPos())
                    return True
        elif watched is self.tabs and event.type() is QEvent.Type.Resize:
            self._place_empty_state()
        return super().eventFilter(watched, event)

    def nativeEvent(self, event_type: QByteArray, message: int) -> object:
        """转发 Windows 原生消息，实现自定义标题行的拖动与最大化铺满。"""
        result = handle_native_event(self, bytes(event_type), message)
        if result is not None:
            return result
        return super().nativeEvent(event_type, message)

    def _show_tab_menu(self, index: int, global_pos: QPoint) -> None:
        """在指定位置弹出标签菜单（独立方法便于测试替换）。"""
        self._build_tab_menu(index).exec(global_pos)

    def _build_tab_menu(self, index: int) -> QMenu:
        """构造标签右键菜单，动作作用于指定标签。"""
        menu = QMenu(self)
        rename_action = menu.addAction("重命名…")
        rename_action.triggered.connect(lambda: self._prompt_rename(index))
        close_action = menu.addAction("关闭当前会话")
        close_action.triggered.connect(lambda: self._close_tab(index))
        menu.addSeparator()
        new_action = menu.addAction("新建会话")
        new_action.triggered.connect(self._new_session)
        return menu

    def _ask_session_title(self, initial: str) -> str | None:
        """弹出名称输入框，取消时返回 None。"""
        dialog = QInputDialog(self)
        dialog.setWindowTitle("重命名会话")
        dialog.setLabelText("名称")
        dialog.setInputMode(QInputDialog.InputMode.TextInput)
        dialog.setTextValue(initial)
        # QInputDialog.lineEdit() 在 PySide6 未暴露，改用 findChild 取内部输入框。
        editor = dialog.findChild(QLineEdit)
        if editor is not None:
            editor.setMaxLength(MAX_SESSION_TITLE_LENGTH)
            editor.selectAll()
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return dialog.textValue()

    def _prompt_rename(self, index: int) -> None:
        """对指定标签发起重命名，失败时提示校验信息。"""
        widget = self.tabs.widget(index)
        if not isinstance(widget, SessionTab):
            return
        title = self._ask_session_title(widget.controller.title)
        if title is None or not title.strip():
            return
        try:
            widget.controller.rename(title)
        except DomainError as exc:
            QMessageBox.warning(self, "重命名失败", exc.message)

    def _on_tab_title_changed(self, tab: SessionTab, title: str) -> None:
        """快照标题变化后刷新标签文本、tooltip 并触发保存。"""
        index = self.tabs.indexOf(tab)
        if index < 0:
            return
        self.tabs.setTabText(index, title)
        self.tabs.setTabToolTip(index, title)
        self._schedule_save()

    def _on_tab_state_changed(self, tab: SessionTab, state: SessionState) -> None:
        """会话状态变化后刷新标签栏状态圆点和快捷发送可用性。"""
        index = self.tabs.indexOf(tab)
        if index >= 0:
            self.tabs.setTabIcon(index, state_icon(state))
        if self.tabs.currentWidget() is tab:
            self._sync_quick_send_state()

    def _on_current_tab_changed(self, _index: int) -> None:
        """切换标签后让顶部按钮反映新标签的侧栏、视图和连接状态。"""
        self._sync_header_buttons()
        tab = self.tabs.currentWidget()
        if isinstance(tab, SessionTab) and self.quick_send_panel is not None:
            self.quick_send_panel.set_default_mode(tab.send_panel.send_mode)

    def _sync_quick_send_state(self) -> None:
        """把当前活动标签的连接状态同步到右侧快捷发送面板。"""
        if self.quick_send_panel is None:
            return
        tab = self.tabs.currentWidget()
        connected = isinstance(tab, SessionTab) and tab.controller.state is SessionState.CONNECTED
        self.quick_send_panel.set_connected(connected)

    def _on_quick_send_toggled(self, visible: bool) -> None:
        """顶部“快捷发送”按钮：展开或收起右侧常驻面板。"""
        self._quick_send_visible = visible
        if visible:
            self._ensure_quick_send_panel().show()
        elif self.quick_send_panel is not None:
            self.quick_send_panel.hide()
        self._sync_header_buttons()
        self._schedule_save()

    def _hide_quick_send_panel(self) -> None:
        """面板标题栏关闭按钮：收起面板并同步顶部按钮。"""
        self._quick_send_visible = False
        if self.quick_send_panel is not None:
            self.quick_send_panel.hide()
        self._sync_header_buttons()
        self._schedule_save()

    def _send_quick_command(self, command: object) -> bool:
        """把右侧面板的发送请求路由到当前活动标签。"""
        tab = self.tabs.currentWidget()
        if not isinstance(tab, SessionTab) or not isinstance(command, QuickCommand):
            return False
        return tab.send_panel.send_quick_command(command)

    def _on_sidebar_button_toggled(self, collapsed: bool) -> None:
        """顶部“收起设置”按钮：对当前标签显示或隐藏左侧设置面板。"""
        tab = self.tabs.currentWidget()
        if isinstance(tab, SessionTab):
            tab.set_sidebar_visible(not collapsed)
        self._sync_header_buttons()

    def _on_view_button_toggled(self, terminal: bool) -> None:
        """顶部“终端/分栏”按钮：对当前标签切换视图模式。"""
        tab = self.tabs.currentWidget()
        if isinstance(tab, SessionTab):
            tab.set_view_mode("terminal" if terminal else "split")
        self._sync_header_buttons()

    def _on_tab_sidebar_visibility(self, tab: SessionTab, _visible: bool) -> None:
        """当前标签的侧栏可见性变化后同步顶部按钮。"""
        if self.tabs.currentWidget() is tab:
            self._sync_header_buttons()

    def _on_tab_view_mode(self, tab: SessionTab, _mode: str) -> None:
        """当前标签的视图模式变化后同步顶部按钮。"""
        if self.tabs.currentWidget() is tab:
            self._sync_header_buttons()

    def _sync_header_buttons(self) -> None:
        """按当前标签同步标签行顶部按钮的可用性、勾选态与文案。"""
        tab = self.tabs.currentWidget()
        enabled = isinstance(tab, SessionTab)
        self.sidebar_toggle_button.setEnabled(enabled)
        self.view_toggle_button.setEnabled(enabled)
        self.quick_send_toggle_button.setEnabled(True)
        with QSignalBlocker(self.quick_send_toggle_button):
            self.quick_send_toggle_button.setChecked(self._quick_send_visible)
        self.quick_send_toggle_button.setToolTip(
            "隐藏右侧快捷发送面板" if self._quick_send_visible else "显示右侧快捷发送面板"
        )
        self._sync_quick_send_state()
        if not isinstance(tab, SessionTab):
            return
        sidebar_visible = tab.sidebar_visible
        with QSignalBlocker(self.sidebar_toggle_button):
            self.sidebar_toggle_button.setChecked(not sidebar_visible)
        self.sidebar_toggle_button.setText("展开设置" if not sidebar_visible else "收起设置")
        terminal = tab.view_mode == "terminal"
        with QSignalBlocker(self.view_toggle_button):
            self.view_toggle_button.setChecked(terminal)
        self.view_toggle_button.setText("分栏" if terminal else "终端")
        self.view_toggle_button.setIcon(svg_icon("split" if terminal else "terminal"))
        self.view_toggle_button.setToolTip(
            "切回分栏视图：显示独立发送编辑器" if terminal else "切换为终端视图：日志与输入同屏"
        )

    def _refresh_tab_state_icons(self) -> None:
        """主题切换后按新配色重绘所有标签的状态圆点。"""
        for index in range(self.tabs.count()):
            widget = self.tabs.widget(index)
            if isinstance(widget, SessionTab):
                self.tabs.setTabIcon(index, state_icon(widget.controller.state))

    def _on_empty_state_link(self, href: str) -> None:
        """空态引导里的“新建会话”链接：复用标签栏“+”与 Ctrl+T 的新建路径。"""
        if href == NEW_SESSION_HREF:
            self._new_session()

    def _sync_empty_state(self) -> None:
        """标签数量变化后切换空态引导的显隐并重新摆放。"""
        self._place_empty_state()
        if self.tabs.count() == 0:
            # 后创建的兄弟控件默认在上层，raise 防御样式表重刷或系统主题事件改变层级。
            self._empty_state.raise_()
        self._empty_state.setVisible(self.tabs.count() == 0)

    def _place_empty_state(self) -> None:
        """把空态引导摆到标签栏下方的内容区，随标签控件尺寸变化自动跟随。"""
        top = self.tab_bar.height()
        self._empty_state.setGeometry(0, top, self.tabs.width(), self.tabs.height() - top)

    def _close_tab(self, index: int) -> None:
        if index < 0:
            return
        widget = self.tabs.widget(index)
        if not isinstance(widget, SessionTab):
            return
        if not widget.request_close():
            return
        if widget.controller.state is SessionState.CLOSED:
            self._finish_tab_close(widget)
            return
        widget.closed.connect(
            lambda tab=widget: self._finish_tab_close(tab),
            Qt.ConnectionType.QueuedConnection,
        )

    def _finish_tab_close(self, widget: SessionTab) -> None:
        """异步关闭完成后移除标签并释放控件树。"""
        index = self.tabs.indexOf(widget)
        if index < 0:
            return
        self._session_manager.remove_session(widget.controller.session_id)
        self.tabs.removeTab(index)
        # removeTab 只把控件移出标签栏，它仍挂在 QTabWidget 下；显式排队销毁，
        # 释放整棵控件树、端口轮询定时器和该会话最多 32 MiB 的记录缓冲。
        widget.deleteLater()
        self._sync_empty_state()
        self._sync_header_buttons()
        self._schedule_save()

    def _clear_current_receive(self) -> None:
        """清空当前标签的接收区；非空缓冲会先确认。"""
        widget = self.tabs.currentWidget()
        if isinstance(widget, SessionTab):
            widget.receive_panel.request_clear()

    def _theme_changed(self, theme: Theme) -> None:
        """“主题”子菜单勾选后立即应用并保存。"""
        self._theme = theme
        app = QApplication.instance()
        if app is not None:
            apply_theme(app, self._theme)
        self._sync_window_chrome()
        refresh_session_tabs(self.tabs, self._data_font_size)
        self._refresh_tab_state_icons()
        # 空态链接的颜色在富文本解析时固化，必须重建文案才会跟随新主题。
        refresh_empty_state(self._empty_state)
        self._schedule_save()

    def _sync_window_chrome(self) -> None:
        """按最近一次解析出的主题同步原生窗体观感（深色边框与圆角）。"""
        if not uses_native_chrome():
            return
        apply_window_theme(self, is_dark=resolved_theme() == "dark")

    def _font_size_changed(self, size: int) -> None:
        """“字号”子菜单档位勾选后应用到全部标签并保存。"""
        self._data_font_size = size
        apply_data_font_size(self.tabs, size)
        self._schedule_save()

    def _receive_buffer_changed(self, size: int) -> None:
        """“接收缓存”子菜单档位勾选后调整全部会话并保存。"""
        try:
            self._session_manager.set_receive_buffer_bytes(size)
        except DomainError as exc:
            QMessageBox.warning(self, "接收缓存设置失败", exc.message)
            return
        self._receive_buffer_bytes = size
        self._schedule_save()

    def _zoom_font(self, step: int) -> None:
        """按预设档位放大或缩小全局字号，到达边界后保持不变。"""
        self._select_font_size(next_font_size(self._data_font_size, step))

    def _reset_font_size(self) -> None:
        """恢复为跟随系统的默认字号。"""
        self._select_font_size(0)

    def _select_font_size(self, size: int) -> None:
        """勾选对应档位动作；勾选变化经回调应用到所有标签。"""
        for action in self.font_size_actions:
            if action.data() == size:
                action.setChecked(True)
                return

    def _on_quick_commands_changed(self, _commands: object) -> None:
        """快捷命令变更后安排全局配置保存。"""
        self._schedule_save()

    def _schedule_save(self) -> None:
        if self._config_store is not None:
            self._save_timer.start()

    def _save_config(self, *, confirm_exit: bool = False) -> bool:
        """保存配置并返回是否可以继续；退出失败时由用户决定是否放弃保存。"""
        if self._config_store is None:
            return True
        active_tab = self.tabs.currentWidget()
        if isinstance(active_tab, SessionTab):
            self._sidebar_visible, self._sidebar_width, self._content_splitter_state = (
                active_tab.layout_state()
            )
        preferences: list[SessionPreferences] = []
        for index in range(self.tabs.count()):
            widget = self.tabs.widget(index)
            if isinstance(widget, SessionTab):
                preferences.append(widget.to_preferences())
        config = AppConfig(
            schema_version=CONFIG_SCHEMA_VERSION,
            theme=self._theme,
            window_geometry=bytes(self.saveGeometry().toBase64()).decode("ascii"),
            window_state=bytes(self.saveState().toBase64()).decode("ascii"),
            active_session_index=max(self.tabs.currentIndex(), 0),
            sessions=tuple(preferences),
            sidebar_visible=self._sidebar_visible,
            sidebar_width=self._sidebar_width,
            content_splitter_state=self._content_splitter_state,
            data_font_size=self._data_font_size,
            receive_buffer_bytes=self._receive_buffer_bytes,
            quick_commands=self._quick_commands.commands,
            quick_send_visible=self._quick_send_visible,
        )
        if config == self._last_saved:
            return True
        try:
            self._config_store.save(config)
            self._last_saved = config
            return True
        except ConfigIOError as exc:
            logger.warning("配置保存失败：%s", exc.message)
            if confirm_exit:
                answer = QMessageBox.question(
                    self,
                    "配置保存失败",
                    f"{exc.message}\n\n退出后窗口布局和标签设置可能无法恢复，仍要退出吗？",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                return answer == QMessageBox.StandardButton.Yes
            self.statusBar().showMessage(exc.message, 5000)
            return False

    def closeEvent(self, event: QCloseEvent) -> None:
        """确认后异步关闭活动会话；全部释放后再真正退出。"""
        if self._shutdown_complete:
            event.accept()
            return
        if self._shutdown_started:
            event.ignore()
            return
        for index in range(self.tabs.count()):
            widget = self.tabs.widget(index)
            if isinstance(widget, SessionTab) and widget.controller.state in {
                SessionState.CONNECTED,
                SessionState.CONNECTING,
                SessionState.DISCONNECTING,
            }:
                answer = QMessageBox.question(
                    self,
                    "退出 QSerialTool",
                    "仍有活动串口会话，确定全部关闭并退出吗？",
                )
                if answer != QMessageBox.StandardButton.Yes:
                    event.ignore()
                    return
                break
        self._save_timer.stop()
        if not self._save_config(confirm_exit=True):
            event.ignore()
            return
        controllers = self._session_manager.sessions
        self._session_manager.begin_close_all(force=True)
        if all(controller.is_closed for controller in controllers):
            self._shutdown_complete = True
            self._session_manager.close_all(force=True, timeout=0)
            event.accept()
            return
        self._shutdown_started = True
        self._shutdown_deadline = monotonic() + 2.0
        self._shutdown_timer.start()
        self.statusBar().showMessage("正在关闭串口...")
        event.ignore()

    def _poll_shutdown(self) -> None:
        """等待全部会话完成关闭；超时后强制收尾并退出。"""
        controllers = self._session_manager.sessions
        if all(controller.is_closed for controller in controllers):
            self._finish_shutdown()
            return
        if monotonic() >= self._shutdown_deadline:
            logger.warning("等待串口线程退出超时，强制关闭剩余会话。")
            self._session_manager.close_all(force=True, timeout=0)
            self._finish_shutdown()

    def _finish_shutdown(self) -> None:
        self._shutdown_timer.stop()
        self._shutdown_complete = True
        self._session_manager.close_all(force=True, timeout=0)
        self.close()
