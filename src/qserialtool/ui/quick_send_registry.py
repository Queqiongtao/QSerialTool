"""全局快捷命令注册表。"""

from PySide6.QtCore import QObject, Signal

from qserialtool.domain import QuickCommand


class QuickCommandRegistry(QObject):
    """保存全局共享的快捷命令，并在修改时广播给所有快捷发送面板。"""

    changed = Signal(object)

    def __init__(
        self,
        commands: tuple[QuickCommand, ...] = (),
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._commands = tuple(commands)

    @property
    def commands(self) -> tuple[QuickCommand, ...]:
        """返回当前快捷命令快照。"""
        return self._commands

    def replace(self, commands: tuple[QuickCommand, ...]) -> None:
        """替换整个列表；内容相同时不重复广播。"""
        normalized = tuple(commands)
        if normalized == self._commands:
            return
        self._commands = normalized
        self.changed.emit(normalized)
