"""测试领域模型默认值、验证和不可变性。"""

from dataclasses import FrozenInstanceError, fields
from datetime import datetime, timezone
from typing import cast

import pytest

from qserialtool.domain import (
    DEFAULT_LINE_ENDING,
    DEFAULT_RECEIVE_BUFFER_BYTES,
    MAX_QUICK_COMMAND_CHARS,
    MAX_QUICK_COMMAND_NAME_CHARS,
    MAX_QUICK_COMMANDS,
    AppConfig,
    ErrorCode,
    LogRecord,
    QuickCommand,
    SerialConfig,
    SessionPreferences,
    SessionSnapshot,
    SessionState,
    UserFacingError,
    ValidationError,
    format_hex,
)


def _preferences(**overrides: object) -> SessionPreferences:
    values: dict[str, object] = {
        "title": "COM1",
        "config": SerialConfig(port="COM1"),
        "display_mode": "text",
        "show_timestamp": True,
        "show_rx": True,
        "show_tx": True,
        "autoscroll": True,
        "auto_log_enabled": False,
        "auto_log_format": "csv",
        "auto_log_directory": "",
        "send_history": (),
    }
    values.update(overrides)
    return SessionPreferences(**values)  # type: ignore[arg-type]


def test_serial_config_defaults() -> None:
    config = SerialConfig(port="COM1")

    assert config.baudrate == 115200
    assert config.bytesize == 8
    assert config.parity == "N"
    assert config.stopbits == 1.0
    assert config.flow_control == "none"
    assert config.dtr is True
    assert config.rts is True
    assert config.encoding == "utf-8"


def test_session_preferences_default_to_lf_line_ending() -> None:
    assert _preferences().line_ending == DEFAULT_LINE_ENDING == "lf"


@pytest.mark.parametrize(
    "overrides",
    [
        {"baudrate": 9600, "bytesize": 7, "parity": "E", "stopbits": 2.0},
        {"baudrate": 1, "bytesize": 5, "parity": "O", "stopbits": 1.5},
        {"bytesize": 6, "parity": "M", "flow_control": "xonxoff"},
        {"bytesize": 8, "parity": "S", "flow_control": "rtscts"},
        {"flow_control": "dsrdtr", "dtr": False, "rts": False, "encoding": "ascii"},
    ],
)
def test_serial_config_accepts_supported_values(overrides: dict[str, object]) -> None:
    SerialConfig(port="COM1", **overrides)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "overrides",
    [
        {"port": cast(str, 1)},
        {"baudrate": 0},
        {"baudrate": True},
        {"bytesize": 9},
        {"parity": "X"},
        {"stopbits": 3.0},
        {"stopbits": True},
        {"flow_control": "software"},
        {"dtr": 1},
        {"rts": 0},
        {"encoding": "utf-16"},
    ],
)
def test_serial_config_rejects_invalid_values(overrides: dict[str, object]) -> None:
    values = {"port": "COM1", **overrides}
    with pytest.raises(ValidationError):
        SerialConfig(**values)  # type: ignore[arg-type]


def test_serial_config_allows_empty_port_until_connect() -> None:
    config = SerialConfig(port="")
    config.validate()

    with pytest.raises(ValidationError):
        config.validate_for_connect()


def test_log_record_from_bytes_derives_text_and_hex() -> None:
    timestamp = datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc)
    record = LogRecord.from_bytes(
        timestamp_utc=timestamp,
        direction="rx",
        raw="中文".encode("gb18030"),
        encoding="gb18030",
        session_id="session-1",
    )

    assert record.text == "中文"
    assert record.hex_text == "D6 D0 CE C4"
    assert record.raw == "中文".encode("gb18030")
    assert record.timestamp_utc is timestamp


def test_log_record_hex_text_is_derived_on_access(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[bytes] = []

    def counting_format_hex(data: bytes) -> str:
        calls.append(data)
        return format_hex(data)

    monkeypatch.setattr("qserialtool.domain.models.format_hex", counting_format_hex)
    record = LogRecord.from_bytes(
        timestamp_utc=datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc),
        direction="rx",
        raw=b"\x00\xff",
        encoding="utf-8",
        session_id="session-1",
    )

    assert calls == []
    assert record.hex_text == "00 FF"
    assert record.hex_text == "00 FF"
    assert calls == [b"\x00\xff", b"\x00\xff"]


def test_log_record_does_not_store_hex_text_field() -> None:
    assert "hex_text" not in {field.name for field in fields(LogRecord)}


def test_log_record_empty_bytes_has_empty_hex_text() -> None:
    record = LogRecord.from_bytes(
        timestamp_utc=datetime.now(timezone.utc),
        direction="system",
        raw=b"",
        encoding="utf-8",
        session_id="session-1",
    )

    assert record.hex_text == ""


def test_log_record_accepts_text_completed_from_previous_chunk() -> None:
    data = "串口".encode()
    record = LogRecord.from_bytes(
        timestamp_utc=datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc),
        direction="rx",
        raw=data[2:],
        encoding="utf-8",
        session_id="session-1",
        text="串口",
    )

    assert record.text == "串口"
    assert record.hex_text == "B2 E5 8F A3"


@pytest.mark.parametrize(
    "overrides",
    [
        {"timestamp_utc": datetime(2026, 10, 1)},
        {"direction": "invalid"},
        {"raw": "text"},
        {"encoding": "utf-16"},
        {"session_id": ""},
        {"text": b"wrong"},
    ],
)
def test_log_record_rejects_invalid_or_untrusted_values(overrides: dict[str, object]) -> None:
    values: dict[str, object] = {
        "timestamp_utc": datetime.now(timezone.utc),
        "direction": "rx",
        "raw": b"\x00",
        "encoding": "utf-8",
        "text": "\x00",
        "session_id": "session-1",
    }
    values.update(overrides)
    with pytest.raises(ValidationError):
        LogRecord(**values)  # type: ignore[arg-type]


def test_log_record_is_immutable() -> None:
    record = LogRecord.from_bytes(
        timestamp_utc=datetime.now(timezone.utc),
        direction="tx",
        raw=b"ok",
        encoding="utf-8",
        session_id="session-1",
    )
    with pytest.raises(FrozenInstanceError):
        record.text = "changed"  # type: ignore[misc]


def test_session_snapshot_validates_counter_values() -> None:
    state = SessionState.DISCONNECTED
    config = SerialConfig(port="COM1")
    with pytest.raises(ValidationError):
        SessionSnapshot("s", "COM1", cast(SessionState, "bad"), config, None, 0, 0, 0)
    with pytest.raises(ValidationError):
        SessionSnapshot("s", "COM1", state, config, None, -1, 0, 0)


def test_session_snapshot_accepts_user_error() -> None:
    user_error = UserFacingError(ErrorCode.PORT_BUSY, "端口忙", True)
    snapshot = SessionSnapshot(
        "s",
        "COM1",
        SessionState.ERROR,
        SerialConfig(port="COM1"),
        user_error,
        1,
        2,
        3,
    )

    assert snapshot.last_error is user_error


def test_session_preferences_rejects_mutable_or_oversized_history() -> None:
    with pytest.raises(ValidationError):
        _preferences(send_history=["one"])
    with pytest.raises(ValidationError):
        _preferences(send_history=tuple(str(index) for index in range(101)))
    with pytest.raises(ValidationError):
        _preferences(send_history=(1,))


def test_session_preferences_accepts_empty_log_directory() -> None:
    preferences = _preferences()
    assert preferences.auto_log_directory == ""


def test_session_preferences_validates_view_mode() -> None:
    assert _preferences().view_mode == "split"
    assert _preferences(view_mode="terminal").view_mode == "terminal"
    with pytest.raises(ValidationError):
        _preferences(view_mode="fullscreen")


def test_session_preferences_defaults_wrap_enabled() -> None:
    assert _preferences().wrap_enabled is True
    assert _preferences(wrap_enabled=False).wrap_enabled is False

    for value in (1, 0, "yes", None):
        with pytest.raises(ValidationError):
            _preferences(wrap_enabled=value)


def test_session_preferences_defaults_terminal_timestamp() -> None:
    assert _preferences().terminal_timestamp is False
    assert _preferences(terminal_timestamp=True).terminal_timestamp is True

    for value in (1, 0, "yes", None):
        with pytest.raises(ValidationError):
            _preferences(terminal_timestamp=value)


def test_session_preferences_defaults_terminal_input_mode() -> None:
    assert _preferences().terminal_input_mode == "raw"
    assert _preferences(terminal_input_mode="line").terminal_input_mode == "line"

    for value in ("invalid", 1, None):
        with pytest.raises(ValidationError):
            _preferences(terminal_input_mode=value)


def test_app_config_validates_active_session_index() -> None:
    preferences = _preferences()
    config = AppConfig(1, "system", None, None, 0, (preferences,))
    assert config.active_session_index == 0

    with pytest.raises(ValidationError):
        AppConfig(1, "system", None, None, 1, (preferences,))
    with pytest.raises(ValidationError):
        AppConfig(1, "system", None, None, 1, ())


@pytest.mark.parametrize(
    "overrides",
    [
        {"schema_version": 0},
        {"theme": "blue"},
        {"window_geometry": 1},
        {"window_state": 1},
        {"active_session_index": -1},
        {"sessions": []},
        {"quick_send_visible": 1},
    ],
)
def test_app_config_rejects_invalid_values(overrides: dict[str, object]) -> None:
    values: dict[str, object] = {
        "schema_version": 1,
        "theme": "system",
        "window_geometry": None,
        "window_state": None,
        "active_session_index": 0,
        "sessions": (),
    }
    values.update(overrides)
    with pytest.raises(ValidationError):
        AppConfig(**values)  # type: ignore[arg-type]


def test_app_config_validates_receive_buffer_bytes() -> None:
    assert AppConfig(1, "system", None, None, 0, ()).receive_buffer_bytes == (
        DEFAULT_RECEIVE_BUFFER_BYTES
    )

    for size in (1 * 1024 * 1024, 16 * 1024 * 1024, 64 * 1024 * 1024, 512 * 1024 * 1024):
        config = AppConfig(1, "system", None, None, 0, (), receive_buffer_bytes=size)
        assert config.receive_buffer_bytes == size

    for size in (0, -1, 512 * 1024 * 1024 + 1, 16.0, True, "32"):
        with pytest.raises(ValidationError):
            AppConfig(1, "system", None, None, 0, (), receive_buffer_bytes=size)  # type: ignore[arg-type]


def test_app_config_validates_data_font_size() -> None:
    assert AppConfig(1, "system", None, None, 0, ()).data_font_size == 0

    for size in (0, 8, 16, 28):
        config = AppConfig(1, "system", None, None, 0, (), data_font_size=size)
        assert config.data_font_size == size

    for size in (-1, 7, 29, 16.0, True, "big"):
        with pytest.raises(ValidationError):
            AppConfig(1, "system", None, None, 0, (), data_font_size=size)  # type: ignore[arg-type]


def test_quick_command_validates_name_content_and_mode() -> None:
    assert QuickCommand("重启设备", "AT+RESET").mode == "text"
    assert QuickCommand("测试帧", "AA 55", "hex").content == "AA 55"

    for name, content, mode in (
        ("", "AT", "text"),
        ("   ", "AT", "text"),
        ("x" * (MAX_QUICK_COMMAND_NAME_CHARS + 1), "AT", "text"),
        ("重启设备", "", "text"),
        ("重启设备", "   ", "text"),
        ("重启设备", "x" * (MAX_QUICK_COMMAND_CHARS + 1), "text"),
        ("重启设备", "AT", "binary"),
        ("重启设备", "GG", "hex"),
        ("重启设备", "  ", "hex"),
    ):
        with pytest.raises(ValidationError):
            QuickCommand(name, content, mode)  # type: ignore[arg-type]


def test_app_config_validates_quick_commands() -> None:
    command = QuickCommand("重启设备", "AT")
    config = AppConfig(1, "system", None, None, 0, (), quick_commands=(command,))
    assert config.quick_commands == (command,)

    for value in ([command], ("AT",), None):
        with pytest.raises(ValidationError):
            AppConfig(
                1,
                "system",
                None,
                None,
                0,
                (),
                quick_commands=value,  # type: ignore[arg-type]
            )

    with pytest.raises(ValidationError):
        AppConfig(
            1,
            "system",
            None,
            None,
            0,
            (),
            quick_commands=(QuickCommand("AT", "a"), QuickCommand("at", "b")),
        )

    with pytest.raises(ValidationError):
        AppConfig(
            1,
            "system",
            None,
            None,
            0,
            (),
            quick_commands=tuple(
                QuickCommand(f"命令-{index}", f"command-{index}")
                for index in range(MAX_QUICK_COMMANDS + 1)
            ),
        )


def test_app_config_validates_quick_send_visible() -> None:
    assert AppConfig(1, "system", None, None, 0, ()).quick_send_visible is False
    assert AppConfig(1, "system", None, None, 0, (), quick_send_visible=True).quick_send_visible
