"""Update dialog: check an optional source and launch a verified installer."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QVBoxLayout,
)

from ..model import APP_NAME, APP_VERSION
from ..updater import (
    UpdateCheck, UpdateError, UpdateManifest, check_for_update,
    default_update_source, download_installer,
)
from .theme import make_button


class _CheckWorker(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, source: str, parent=None):
        super().__init__(parent)
        self.source = source

    def run(self) -> None:
        try:
            result = check_for_update(self.source)
        except Exception as exc:  # UpdateError and unexpected network errors
            self.failed.emit(str(exc) or "检查更新失败")
        else:
            self.succeeded.emit(result)


class _DownloadWorker(QThread):
    progress = Signal(int, int)
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, manifest: UpdateManifest, parent=None, download_dir=None):
        super().__init__(parent)
        self.manifest = manifest
        self.download_dir = download_dir

    def run(self) -> None:
        try:
            path = download_installer(
                self.manifest,
                progress=lambda done, total: self.progress.emit(int(done), int(total)),
                dest_dir=self.download_dir,
            )
        except Exception as exc:
            self.failed.emit(str(exc) or "下载安装包失败")
        else:
            self.succeeded.emit(str(path))


class UpdateDialog(QDialog):
    def __init__(self, source: str,
                 save_source: Callable[[str], None] | None = None,
                 parent=None, download_dir=None):
        super().__init__(parent)
        self.setWindowTitle("检查更新")
        self.setModal(True)
        self.setMinimumWidth(560)
        self._save_source = save_source
        self._download_dir = download_dir
        self._worker: QThread | None = None
        self._manifest: UpdateManifest | None = None
        self._pending_accept = False
        self.installer_path: str | None = None
        self._builtin_source = bool(source.strip()) and source.strip() == default_update_source()

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(12)
        title = QLabel("检查更新")
        title.setProperty("role", "h1")
        root.addWidget(title)
        current = QLabel(f"{APP_NAME} {APP_VERSION} · 安装版可用新版本安装包直接原地升级，保留项目数据。")
        current.setProperty("role", "small")
        current.setWordWrap(True)
        root.addWidget(current)

        self.source_label = QLabel("更新源")
        self.source_label.setProperty("role", "small")
        root.addWidget(self.source_label)
        self.source_edit = QLineEdit(source)
        self.source_edit.setPlaceholderText(
            "https://example.com/keyflow/latest.json 或 D:\\分享\\keyflow\\latest.json")
        root.addWidget(self.source_edit)
        self.source_hint = QLabel(
            "填写 latest.json 的 HTTPS 地址，或本地/共享文件夹路径；"
            "留空则不检查更新。远程只接受 HTTPS，安装包必须通过 SHA-256 校验。")
        self.source_hint.setProperty("role", "tiny")
        self.source_hint.setWordWrap(True)
        root.addWidget(self.source_hint)
        self.source_info = QLabel("更新源：GitHub Releases（已内置，无需填写）")
        self.source_info.setProperty("role", "small")
        self.source_info.setWordWrap(True)
        self.source_info.setToolTip(default_update_source())
        root.addWidget(self.source_info)
        if self._builtin_source:
            self.source_label.hide()
            self.source_edit.hide()
            self.source_hint.hide()
            self.source_info.show()
        else:
            self.source_info.hide()

        self.status_label = QLabel("填写更新源后点击“检查更新”。" if not source.strip()
                                   else "点击“检查更新”。")
        self.status_label.setProperty("role", "small")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)

        self.notes_label = QLabel()
        self.notes_label.setProperty("role", "tiny")
        self.notes_label.setWordWrap(True)
        self.notes_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.notes_label.hide()
        root.addWidget(self.notes_label)

        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(True)
        self.progress.hide()
        root.addWidget(self.progress)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.check_btn = make_button("检查更新", "primary")
        self.check_btn.clicked.connect(self._on_check)
        self.install_btn = make_button("下载并安装", "primary")
        self.install_btn.clicked.connect(self._on_install)
        self.install_btn.hide()
        self.close_btn = make_button("关闭")
        self.close_btn.clicked.connect(self.reject)
        buttons.addWidget(self.check_btn)
        buttons.addWidget(self.install_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.close_btn)
        root.addLayout(buttons)

    # ------------------------------------------------------------- helpers
    @property
    def source(self) -> str:
        return self.source_edit.text().strip()

    def _save_current_source(self) -> None:
        if self._save_source is not None:
            try:
                self._save_source(self.source)
            except Exception:
                pass

    def _is_busy(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def _set_controls(self, busy: bool, can_install: bool = False) -> None:
        self.check_btn.setEnabled(not busy)
        self.install_btn.setEnabled(not busy and can_install)
        self.close_btn.setEnabled(not busy)
        self.source_edit.setEnabled(not busy)

    def _cleanup_worker(self) -> None:
        worker = self._worker
        self._worker = None
        if worker is not None:
            worker.deleteLater()

    def _on_worker_finished(self) -> None:
        self._cleanup_worker()
        if self._pending_accept:
            self._pending_accept = False
            self.accept()
        else:
            self._set_controls(False, self._manifest is not None)

    # -------------------------------------------------------------- actions
    def _on_check(self) -> None:
        if self._is_busy():
            return
        source = self.source
        if not source:
            self.status_label.setText("请先填写更新源（latest.json 的网址或文件夹）。")
            self.install_btn.hide()
            self._manifest = None
            return
        self._save_current_source()
        self._manifest = None
        self.install_btn.hide()
        self.notes_label.hide()
        self.progress.hide()
        self.status_label.setText("正在检查更新…")
        self._set_controls(True)
        worker = _CheckWorker(source, self)
        self._worker = worker
        worker.succeeded.connect(self._on_checked)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_worker_finished)
        worker.start()

    def _on_checked(self, result: UpdateCheck) -> None:
        if result.available:
            self._manifest = result.manifest
            self.status_label.setText(
                f"发现新版本 {result.manifest.version}（当前 {APP_VERSION}），"
                "点击“下载并安装”将下载校验后自动安装。")
            notes = result.manifest.notes.strip()
            if notes:
                self.notes_label.setText("更新说明：\n" + notes)
                self.notes_label.show()
            else:
                self.notes_label.hide()
            self.check_btn.setEnabled(True)
            self.install_btn.setEnabled(True)
            self.install_btn.show()
        else:
            self._manifest = None
            self.install_btn.hide()
            self.notes_label.hide()
            self.status_label.setText(result.reason or "当前已是最新版本。")
            self.check_btn.setEnabled(True)

    def _on_failed(self, message: str) -> None:
        self._manifest = None
        self.install_btn.hide()
        self.status_label.setText(f"更新失败：{message}")

    def _on_install(self) -> None:
        if self._is_busy() or self._manifest is None:
            return
        self._save_current_source()
        self._set_controls(True)
        self.install_btn.setEnabled(False)
        self.install_btn.hide()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.show()
        self.status_label.setText("正在下载并校验安装包…")
        worker = _DownloadWorker(self._manifest, self, self._download_dir)
        self._worker = worker
        worker.progress.connect(self._on_progress)
        worker.succeeded.connect(self._on_downloaded)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_worker_finished)
        worker.start()

    def _on_progress(self, done: int, total: int) -> None:
        if total > 0:
            self.progress.setRange(0, 100)
            self.progress.setValue(min(100, int(done * 100 / total)))
            self.progress.setFormat(f"{int(done * 100 / total)}%  ({done / 1048576:.1f} / {total / 1048576:.1f} MB)")
        else:
            self.progress.setRange(0, 0)
            self.progress.setFormat(f"{done / 1048576:.1f} MB")

    def _on_downloaded(self, path: str) -> None:
        self.installer_path = path
        self.progress.setValue(100)
        self.status_label.setText("安装包已校验，准备启动安装程序并重新打开应用…")
        self._pending_accept = True

    def reject(self) -> None:
        if self._is_busy():
            self.status_label.setText("请等待当前操作完成后再关闭。")
            return
        super().reject()
