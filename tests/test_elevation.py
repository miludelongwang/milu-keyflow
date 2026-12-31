from pathlib import Path

from keyflow import elevation


def test_admin_process_is_not_relaunched(monkeypatch):
    monkeypatch.delenv(elevation.ELEVATE_DISABLE_ENV, raising=False)
    calls = []
    result = elevation.ensure_admin(
        script=Path("C:/KeyFlow/app.py"),
        argv=[],
        is_admin_fn=lambda: True,
        shell_execute_fn=lambda *a: calls.append(a) or 33,
        message_fn=lambda *a: calls.append("msg"),
    )
    assert result is False
    assert calls == []


def test_dev_environment_can_disable_elevation(monkeypatch):
    monkeypatch.setenv(elevation.ELEVATE_DISABLE_ENV, "1")
    calls = []
    result = elevation.ensure_admin(
        script=Path("C:/KeyFlow/app.py"),
        argv=[],
        is_admin_fn=lambda: False,
        shell_execute_fn=lambda *a: calls.append(a) or 33,
        message_fn=lambda *a: calls.append("msg"),
    )
    assert result is False
    assert calls == []


def test_non_admin_relaunches_self_with_runas(monkeypatch):
    monkeypatch.delenv(elevation.ELEVATE_DISABLE_ENV, raising=False)
    calls = []
    result = elevation.ensure_admin(
        script=Path("C:/KeyFlow/app.py"),
        argv=["--example", "a b"],
        executable="C:/KeyFlow/.venv/Scripts/pythonw.exe",
        is_admin_fn=lambda: False,
        shell_execute_fn=lambda exe, params, cwd: calls.append((exe, params, cwd)) or 42,
        message_fn=lambda *a: calls.append(("msg", a)),
    )
    assert result is True
    assert len(calls) == 1
    exe, params, cwd = calls[0]
    assert exe == "C:/KeyFlow/.venv/Scripts/pythonw.exe"
    assert "app.py" in params
    # both arguments survive in the reconstructed command line
    assert "--example" in params and '"a b"' in params
    assert cwd.replace("\\", "/").lower().endswith("keyflow")


def test_cancelled_uac_shows_clear_message(monkeypatch):
    monkeypatch.delenv(elevation.ELEVATE_DISABLE_ENV, raising=False)
    messages = []
    result = elevation.ensure_admin(
        script=Path("C:/KeyFlow/app.py"),
        argv=[],
        is_admin_fn=lambda: False,
        shell_execute_fn=lambda *a: 5,  # ERROR_ACCESS_DENIED / cancelled
        message_fn=lambda text, title="": messages.append(text),
    )
    assert result is True
    assert messages and "管理员权限" in messages[0]
    assert "用户账户控制" in messages[0]


def test_shell_execute_failure_is_reported(monkeypatch):
    monkeypatch.delenv(elevation.ELEVATE_DISABLE_ENV, raising=False)
    messages = []

    def boom(*args):
        raise OSError("boom")

    result = elevation.ensure_admin(
        script=Path("C:/KeyFlow/app.py"),
        argv=[],
        is_admin_fn=lambda: False,
        shell_execute_fn=boom,
        message_fn=lambda text, title="": messages.append(text),
    )
    assert result is True
    assert messages and "请求管理员权限失败" in messages[0]
