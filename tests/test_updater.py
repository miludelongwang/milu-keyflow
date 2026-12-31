import hashlib
import json

import pytest

from keyflow import updater
from keyflow.model import WorkspaceSettings
from keyflow.updater import (
    UpdateError, check_for_update, download_installer, fetch_manifest,
    is_newer, launch_installer, version_tuple,
)


def _release(tmp_path, version="9.9.9", payload=b"MZ-fake-installer"):
    installer = tmp_path / "mi-lu-keyflow-Setup.exe"
    installer.write_bytes(payload)
    sha = hashlib.sha256(payload).hexdigest()
    manifest = tmp_path / "latest.json"
    manifest.write_text(json.dumps({
        "version": version,
        "url": installer.name,
        "sha256": sha,
        "notes": "修复了一些问题",
        "size": len(payload),
    }, ensure_ascii=False), encoding="utf-8")
    return manifest, installer, sha


def test_version_comparison():
    assert version_tuple("v1.2.3") == (1, 2, 3)
    assert is_newer("1.10.0", "1.9.9")
    assert not is_newer("1.1.0", "1.1.0")
    assert not is_newer("1.0.9", "1.1.0")
    with pytest.raises(UpdateError):
        version_tuple("not-a-version")


def test_manifest_from_folder_and_local_installer(tmp_path):
    manifest, installer, sha = _release(tmp_path)
    result = fetch_manifest(str(tmp_path))
    assert result.version == "9.9.9"
    assert result.remote is False
    assert result.installer == str(installer)
    assert result.sha256 == sha
    assert result.notes == "修复了一些问题"
    assert result.size == installer.stat().st_size

    # A full path to latest.json works too, and old versions are not updates.
    assert fetch_manifest(str(manifest)).version == "9.9.9"
    check = check_for_update(str(tmp_path), current="1.1.0")
    assert check.available is True
    old = check_for_update(str(tmp_path), current="99.0.0")
    assert old.available is False and "最新版本" in old.reason


def test_download_installer_verifies_hash_and_reports_progress(tmp_path):
    manifest_path, installer, sha = _release(tmp_path)
    manifest = fetch_manifest(str(manifest_path))
    progress = []
    target = download_installer(manifest, lambda done, total: progress.append((done, total)),
                                dest_dir=tmp_path / "download")
    assert target.exists()
    assert target.read_bytes() == installer.read_bytes()
    assert progress and progress[-1][0] == installer.stat().st_size
    assert progress[-1][1] == installer.stat().st_size


def test_download_rejects_hash_mismatch(tmp_path):
    manifest_path, installer, _sha = _release(tmp_path)
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    data["sha256"] = "0" * 64
    manifest_path.write_text(json.dumps(data), encoding="utf-8")
    manifest = fetch_manifest(str(manifest_path))
    dest = tmp_path / "download"
    with pytest.raises(UpdateError, match="SHA-256"):
        download_installer(manifest, dest_dir=dest)
    assert not list(dest.glob("*"))


@pytest.mark.parametrize("payload", [
    "not json",
    json.dumps({"version": "1.2.0", "url": "Setup.exe"}),
    json.dumps({"version": "bad", "url": "Setup.exe", "sha256": "0" * 64}),
    json.dumps({"version": "1.2.0", "url": "", "sha256": "0" * 64}),
])
def test_invalid_manifests_are_readable_errors(tmp_path, payload):
    (tmp_path / "latest.json").write_text(payload, encoding="utf-8")
    with pytest.raises(UpdateError):
        fetch_manifest(str(tmp_path))


def test_remote_update_requires_https_and_missing_files_error(tmp_path):
    with pytest.raises(UpdateError, match="HTTPS"):
        fetch_manifest("http://example.com/keyflow/latest.json")
    with pytest.raises(UpdateError, match="无法读取更新清单"):
        fetch_manifest(str(tmp_path / "missing.json"))


def test_launch_installer_arguments(tmp_path, monkeypatch):
    calls = []

    class FakePopen:
        def __init__(self, args, **kwargs):
            calls.append((args, kwargs))

    monkeypatch.setattr(updater.subprocess, "Popen", FakePopen)
    installer = tmp_path / "Setup.exe"
    launch_installer(installer, wait_pid=4321, no_relaunch=True)
    args, kwargs = calls[-1]
    assert args == [str(installer), "/S", "/WAITPID=4321", "/NORELAUNCH"]
    assert kwargs.get("close_fds") is True
    launch_installer(installer)
    args, _ = calls[-1]
    assert args == [str(installer), "/S"]


def test_default_update_source_helper(monkeypatch):
    assert isinstance(updater.default_update_source(), str)
    assert updater.GITHUB_UPDATE_SOURCE == (
        "https://github.com/miludelongwang/milu-keyflow/releases/latest/download/latest.json")
    # Without a build-time value the source code still defaults to the
    # maintainer's GitHub Releases, so users never have to fill it in.
    monkeypatch.setattr(updater, "_DEFAULT_UPDATE_SOURCE", "")
    assert updater.default_update_source() == updater.GITHUB_UPDATE_SOURCE
    monkeypatch.setattr(
        updater, "_DEFAULT_UPDATE_SOURCE",
        "https://github.com/example/milu-keyflow/releases/latest/download/latest.json",
    )
    assert updater.default_update_source() == (
        "https://github.com/example/milu-keyflow/releases/latest/download/latest.json")


def test_update_source_setting_roundtrip_and_old_data():
    settings = WorkspaceSettings(update_source="D:/share/keyflow/latest.json")
    restored = WorkspaceSettings.from_dict(settings.to_dict())
    assert restored.update_source == "D:/share/keyflow/latest.json"
    old = WorkspaceSettings.from_dict({"global_start_hotkey": "F9"})
    assert old.update_source == ""
