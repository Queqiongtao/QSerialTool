"""领域模型和不可变数据快照。"""

from dataclasses import dataclass
from datetime import datetime

from .codecs import decode_text, format_hex, parse_hex
from .errors import UserFacingError, ValidationError
from .states import SessionState
from .types import (
    DEFAULT_DATA_FONT_SIZE,
    DEFAULT_LINE_ENDING,
    DEFAULT_RECEIVE_BUFFER_BYTES,
    MAX_DATA_FONT_SIZE,
    MAX_PERIODIC_INTERVAL_MS,
    MAX_QUICK_COMMAND_CHARS,
    MAX_QUICK_COMMAND_NAME_CHARS,
    MAX_QUICK_COMMANDS,
    MAX_RECEIVE_BUFFER_BYTES,
    MAX_SEND_HISTORY,
    MAX_SIDEBAR_WIDTH,
    MIN_DATA_FONT_SIZE,
    MIN_PERIODIC_INTERVAL_MS,
    MIN_RECEIVE_BUFFER_BYTES,
    MIN_SIDEBAR_WIDTH,
    SUPPORTED_BYTESIZES,
    SUPPORTED_ENCODINGS,
    SUPPORTED_FLOW_CONTROLS,
    SUPPORTED_LOG_DIRECTIONS,
    SUPPORTED_LOG_FORMATS,
    SUPPORTED_PARITIES,
    SUPPORTED_STOPBITS,
    SUPPORTED_TERMINAL_INPUT_MODES,
    SUPPORTED_THEMES,
    SUPPORTED_VIEW_MODES,
    DisplayMode,
    EncodingName,
    FlowControl,
    LineEnding,
    LogDirection,
    LogFormat,
    Parity,
    TerminalInputMode,
    Theme,
    ViewMode,
)


def _require_string(value: object, field_name: str, *, allow_empty: bool = False) -> None:
    if not isinstance(value, str):
        raise ValidationError(f"{field_name} 必须是字符串。")
    if not allow_empty and not value.strip():
        raise ValidationError(f"{field_name} 不能为空。")


def _require_bool(value: object, field_name: str) -> None:
    if type(value) is not bool:
        raise ValidationError(f"{field_name} 必须是布尔值。")


def _require_non_negative_int(value: object, field_name: str) -> None:
    if type(value) is not int or value < 0:
        raise ValidationError(f"{field_name} 必须是非负整数。")


def _require_receive_buffer_bytes(value: object) -> None:
    if type(value) is not int or not MIN_RECEIVE_BUFFER_BYTES <= value <= MAX_RECEIVE_BUFFER_BYTES:
        raise ValidationError("接收缓存必须在 1 MiB 到 512 MiB 之间。")


@dataclass(frozen=True, slots=True)
class SerialConfig:
    """单个串口会话的连接参数。"""

    port: str
    baudrate: int = 115200
    bytesize: int = 8
    parity: Parity = "N"
    stopbits: float = 1.0
    flow_control: FlowControl = "none"
    dtr: bool = True
    rts: bool = True
    encoding: EncodingName = "utf-8"

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        """验证不依赖当前连接状态的字段。"""
        _require_string(self.port, "端口", allow_empty=True)
        if type(self.baudrate) is not int or self.baudrate <= 0:
            raise ValidationError("波特率必须是正整数。")
        if type(self.bytesize) is not int or self.bytesize not in SUPPORTED_BYTESIZES:
            raise ValidationError("数据位仅允许 5、6、7、8。")
        if self.parity not in SUPPORTED_PARITIES:
            raise ValidationError("校验位仅允许 N、E、O、M、S。")
        if (
            type(self.stopbits) not in {int, float}
            or float(self.stopbits) not in SUPPORTED_STOPBITS
        ):
            raise ValidationError("停止位仅允许 1、1.5、2。")
        if self.flow_control not in SUPPORTED_FLOW_CONTROLS:
            raise ValidationError("流控策略不受支持。")
        _require_bool(self.dtr, "DTR")
        _require_bool(self.rts, "RTS")
        if self.encoding not in SUPPORTED_ENCODINGS:
            raise ValidationError("不支持的文本编码。")

    def validate_for_connect(self) -> None:
        """连接前验证，包括端口不能为空。"""
        self.validate()
        if not self.port.strip():
            raise ValidationError("连接前必须选择串口。")


@dataclass(frozen=True, slots=True)
class LogRecord:
    """一条不可变的串口数据或系统事件记录。

    ``text`` 通常也由 ``raw`` 派生，但跨块解码时它可能包含由上一块未完成字节
    补全的字符，因此需要随记录保存。``hex_text`` 始终可由 ``raw`` 完整派生，
    改为按需计算的只读属性，避免每条记录常驻约 3 倍原始字节的 HEX 文本。
    """

    timestamp_utc: datetime
    direction: LogDirection
    raw: bytes
    encoding: EncodingName
    text: str
    session_id: str

    def __post_init__(self) -> None:
        if self.timestamp_utc.tzinfo is None or self.timestamp_utc.utcoffset() is None:
            raise ValidationError("日志时间必须包含时区信息。")
        if self.direction not in SUPPORTED_LOG_DIRECTIONS:
            raise ValidationError("日志方向不受支持。")
        if not isinstance(self.raw, bytes):
            raise ValidationError("日志原始数据必须是 bytes。")
        if self.encoding not in SUPPORTED_ENCODINGS:
            raise ValidationError("日志编码不受支持。")
        _require_string(self.session_id, "会话 ID")
        _require_string(self.text, "日志文本", allow_empty=True)

    @property
    def hex_text(self) -> str:
        """按需返回由原始字节派生的大写、空格分隔 HEX 文本。"""
        return format_hex(self.raw)

    @classmethod
    def from_bytes(  # noqa: PLR0913
        cls,
        *,
        timestamp_utc: datetime,
        direction: LogDirection,
        raw: bytes,
        encoding: EncodingName,
        session_id: str,
        text: str | None = None,
    ) -> "LogRecord":
        """从原始字节创建记录；省略 ``text`` 时按编码完整解码。"""
        return cls(
            timestamp_utc=timestamp_utc,
            direction=direction,
            raw=raw,
            encoding=encoding,
            text=decode_text(raw, encoding) if text is None else text,
            session_id=session_id,
        )


@dataclass(frozen=True, slots=True)
class SessionSnapshot:
    """供 UI 只读渲染的会话状态快照。"""

    session_id: str
    title: str
    state: SessionState
    config: SerialConfig
    last_error: UserFacingError | None
    rx_bytes: int
    tx_bytes: int
    dropped_records: int

    def __post_init__(self) -> None:
        _require_string(self.session_id, "会话 ID")
        _require_string(self.title, "会话标题")
        if not isinstance(self.state, SessionState):
            raise ValidationError("会话状态必须是 SessionState。")
        if not isinstance(self.config, SerialConfig):
            raise ValidationError("config 必须是 SerialConfig。")
        if self.last_error is not None and not isinstance(self.last_error, UserFacingError):
            raise ValidationError("last_error 必须是 UserFacingError 或 None。")
        _require_non_negative_int(self.rx_bytes, "RX 字节数")
        _require_non_negative_int(self.tx_bytes, "TX 字节数")
        _require_non_negative_int(self.dropped_records, "丢弃记录数")


@dataclass(frozen=True, slots=True)
class SessionPreferences:
    """需要跨启动保存的单标签偏好。"""

    title: str
    config: SerialConfig
    display_mode: DisplayMode
    show_timestamp: bool
    show_rx: bool
    show_tx: bool
    autoscroll: bool
    auto_log_enabled: bool = False
    auto_log_format: LogFormat = "csv"
    auto_log_directory: str = ""
    send_history: tuple[str, ...] = ()
    send_mode: DisplayMode = "text"
    line_ending: LineEnding = DEFAULT_LINE_ENDING
    periodic_interval_ms: int = 1000
    view_mode: ViewMode = "split"
    highlight_enabled: bool = True
    wrap_enabled: bool = True
    terminal_timestamp: bool = False
    terminal_input_mode: TerminalInputMode = "raw"

    def __post_init__(self) -> None:
        _require_string(self.title, "标签标题")
        if not isinstance(self.config, SerialConfig):
            raise ValidationError("config 必须是 SerialConfig。")
        if self.display_mode not in {"text", "hex"}:
            raise ValidationError("显示模式必须是 text 或 hex。")
        for value, field_name in (
            (self.show_timestamp, "show_timestamp"),
            (self.show_rx, "show_rx"),
            (self.show_tx, "show_tx"),
            (self.autoscroll, "autoscroll"),
            (self.auto_log_enabled, "auto_log_enabled"),
        ):
            _require_bool(value, field_name)
        if self.auto_log_format not in SUPPORTED_LOG_FORMATS:
            raise ValidationError("自动日志格式必须是 csv 或 txt。")
        _require_string(self.auto_log_directory, "自动日志目录", allow_empty=True)
        if not isinstance(self.send_history, tuple):
            raise ValidationError("发送历史必须是不可变 tuple。")
        if len(self.send_history) > MAX_SEND_HISTORY:
            raise ValidationError("发送历史不能超过 100 条。")
        if any(not isinstance(item, str) for item in self.send_history):
            raise ValidationError("发送历史只能包含字符串。")
        if self.send_mode not in {"text", "hex"}:
            raise ValidationError("发送模式必须是 text 或 hex。")
        if self.line_ending not in {"none", "cr", "lf", "crlf"}:
            raise ValidationError("换行策略不受支持。")
        if (
            type(self.periodic_interval_ms) is not int
            or not MIN_PERIODIC_INTERVAL_MS <= self.periodic_interval_ms <= MAX_PERIODIC_INTERVAL_MS
        ):
            raise ValidationError("周期发送间隔超出允许范围。")
        if self.view_mode not in SUPPORTED_VIEW_MODES:
            raise ValidationError("视图模式必须是 split 或 terminal。")
        _require_bool(self.highlight_enabled, "highlight_enabled")
        _require_bool(self.wrap_enabled, "wrap_enabled")
        _require_bool(self.terminal_timestamp, "terminal_timestamp")
        if self.terminal_input_mode not in SUPPORTED_TERMINAL_INPUT_MODES:
            raise ValidationError("终端输入模式必须是 line 或 raw。")


@dataclass(frozen=True, slots=True)
class QuickCommand:
    """全局共享的一条快捷发送命令。"""

    name: str
    content: str
    mode: DisplayMode = "text"

    def __post_init__(self) -> None:
        if not isinstance(self.name, str):
            raise ValidationError("快捷命令名称必须是字符串。")
        if not self.name.strip():
            raise ValidationError("快捷命令名称不能为空。")
        if len(self.name) > MAX_QUICK_COMMAND_NAME_CHARS:
            raise ValidationError(f"快捷命令名称不能超过 {MAX_QUICK_COMMAND_NAME_CHARS} 个字符。")
        if not isinstance(self.content, str):
            raise ValidationError("快捷命令内容必须是字符串。")
        if not self.content.strip():
            raise ValidationError("快捷命令内容不能为空。")
        if len(self.content) > MAX_QUICK_COMMAND_CHARS:
            raise ValidationError(f"快捷命令内容不能超过 {MAX_QUICK_COMMAND_CHARS} 个字符。")
        if self.mode not in {"text", "hex"}:
            raise ValidationError("快捷命令格式必须是 text 或 hex。")
        if self.mode == "hex" and not parse_hex(self.content):
            raise ValidationError("HEX 快捷命令不能为空。")


def _require_quick_commands(value: object) -> None:
    if not isinstance(value, tuple):
        raise ValidationError("快捷命令必须是不可变 tuple。")
    if len(value) > MAX_QUICK_COMMANDS:
        raise ValidationError(f"快捷命令不能超过 {MAX_QUICK_COMMANDS} 条。")
    if any(not isinstance(item, QuickCommand) for item in value):
        raise ValidationError("快捷命令只能包含 QuickCommand。")
    names = [item.name.casefold() for item in value]
    if len(set(names)) != len(names):
        raise ValidationError("快捷命令名称不能重复。")


@dataclass(frozen=True, slots=True)
class AppConfig:
    """应用级配置模型。"""

    schema_version: int
    theme: Theme
    window_geometry: str | None
    window_state: str | None
    active_session_index: int
    sessions: tuple[SessionPreferences, ...]
    sidebar_visible: bool = True
    sidebar_width: int = 320
    content_splitter_state: str | None = None
    data_font_size: int = DEFAULT_DATA_FONT_SIZE
    receive_buffer_bytes: int = DEFAULT_RECEIVE_BUFFER_BYTES
    quick_commands: tuple[QuickCommand, ...] = ()
    quick_send_visible: bool = False

    def __post_init__(self) -> None:
        if type(self.schema_version) is not int or self.schema_version <= 0:
            raise ValidationError("配置 schema 版本必须是正整数。")
        if self.theme not in SUPPORTED_THEMES:
            raise ValidationError("主题必须是 system、light 或 dark。")
        if self.window_geometry is not None and not isinstance(self.window_geometry, str):
            raise ValidationError("window_geometry 必须是字符串或 None。")
        if self.window_state is not None and not isinstance(self.window_state, str):
            raise ValidationError("window_state 必须是字符串或 None。")
        _require_non_negative_int(self.active_session_index, "活动标签索引")
        if not isinstance(self.sessions, tuple):
            raise ValidationError("sessions 必须是不可变 tuple。")
        if any(not isinstance(session, SessionPreferences) for session in self.sessions):
            raise ValidationError("sessions 只能包含 SessionPreferences。")
        if self.sessions and self.active_session_index >= len(self.sessions):
            raise ValidationError("活动标签索引超出范围。")
        if not self.sessions and self.active_session_index != 0:
            raise ValidationError("没有标签时活动标签索引必须为 0。")
        if type(self.data_font_size) is not int:
            raise ValidationError("字号必须是整数。")
        if self.data_font_size != DEFAULT_DATA_FONT_SIZE and not (
            MIN_DATA_FONT_SIZE <= self.data_font_size <= MAX_DATA_FONT_SIZE
        ):
            raise ValidationError("字号必须是 0 或 8 到 28 之间。")
        _require_bool(self.sidebar_visible, "sidebar_visible")
        if (
            type(self.sidebar_width) is not int
            or not MIN_SIDEBAR_WIDTH <= self.sidebar_width <= MAX_SIDEBAR_WIDTH
        ):
            raise ValidationError("侧栏宽度必须在 260 到 480 像素之间。")
        if self.content_splitter_state is not None and not isinstance(
            self.content_splitter_state, str
        ):
            raise ValidationError("content_splitter_state 必须是字符串或 None。")
        _require_receive_buffer_bytes(self.receive_buffer_bytes)
        _require_quick_commands(self.quick_commands)
        _require_bool(self.quick_send_visible, "quick_send_visible")
