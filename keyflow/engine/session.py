"""One automation session: project loop, pause/resume, cooperative stop."""
from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..model import Project, WorkspaceSettings
from .executor import (
    Executor, MssScreen, ProjectStopRequested, Runtime, ScreenSource,
    SessionStopped, StepError,
)
from .inputs import Cancelled, InputBackend, WindowsInput


@dataclass
class EngineEvent:
    kind: str                       # log | state | finished
    level: str = "info"
    message: str = ""
    step_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


class _SessionRuntime(Runtime):
    def __init__(self, session: "AutomationSession") -> None:
        self._session = session
        self.stop_event = session._stop

    def checkpoint(self) -> None:
        self._session._checkpoint()

    def sleep(self, seconds: float) -> None:
        self._session._sleep(seconds)


class AutomationSession:
    def __init__(
        self,
        project: Project,
        project_dir: Path,
        settings: WorkspaceSettings,
        input_backend: InputBackend | None = None,
        screen: ScreenSource | None = None,
    ) -> None:
        self.project = project.clone()
        self.project_dir = Path(project_dir)
        self.settings = WorkspaceSettings.from_dict(settings.to_dict())
        self.events: queue.Queue[EngineEvent] = queue.Queue()
        self._stop = threading.Event()
        self._cond = threading.Condition()
        self._paused = False
        self._thread: threading.Thread | None = None
        self.input = input_backend or WindowsInput()
        self.screen = screen or MssScreen()
        self.iterations = 0
        self.finish_reason: str | None = None
        self.error: str | None = None

    # ------------------------------------------------------------- lifecycle
    def start(self) -> None:
        if self.is_alive():
            return
        self._stop.clear()
        with self._cond:
            self._paused = False
        self._thread = threading.Thread(target=self._run, name="KeyFlowSession", daemon=True)
        self._thread.start()

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def paused(self) -> bool:
        with self._cond:
            return self._paused

    def pause(self) -> None:
        if not self.is_alive():
            return
        with self._cond:
            if self._paused:
                return
            self._paused = True
            self._cond.notify_all()
        self._emit(EngineEvent("state", payload={"state": "paused"}))

    def resume(self) -> None:
        with self._cond:
            if not self._paused:
                return
            self._paused = False
            self._cond.notify_all()
        if self.is_alive():
            self._emit(EngineEvent("state", payload={"state": "running"}))

    def stop(self) -> None:
        with self._cond:
            self._stop.set()
            self._paused = False
            self._cond.notify_all()

    def join(self, timeout: float | None = None) -> bool:
        if self._thread is not None:
            self._thread.join(timeout)
        return not self.is_alive()

    # -------------------------------------------------------------- runtime
    def _checkpoint(self) -> None:
        with self._cond:
            while self._paused and not self._stop.is_set():
                self._cond.wait()
            if self._stop.is_set():
                raise SessionStopped()

    def _sleep(self, seconds: float) -> None:
        remaining = max(0.0, float(seconds))
        while remaining > 0:
            self._checkpoint()
            started = time.monotonic()
            with self._cond:
                if self._stop.is_set():
                    raise SessionStopped()
                self._cond.wait(min(remaining, 0.05))
                elapsed = time.monotonic() - started
                if not self._paused:
                    remaining -= elapsed
        self._checkpoint()

    def _executor_log(self, level: str, message: str, step_id: str | None,
                      payload: dict[str, Any]) -> None:
        self._emit(EngineEvent("log", level=level, message=message,
                               step_id=step_id, payload=payload))

    def _emit(self, event: EngineEvent) -> None:
        self.events.put(event)

    def _log(self, level: str, message: str) -> None:
        self._emit(EngineEvent("log", level=level, message=message))

    # ------------------------------------------------------------------ run
    def _run(self) -> None:
        project = self.project
        reason = "completed"
        error: str | None = None
        iterations = 0
        runtime = _SessionRuntime(self)
        executor = Executor(
            self.project_dir, self.settings, self.screen, self.input,
            runtime, self._executor_log,
        )
        loop_desc = "无限循环" if project.loop_mode == "forever" else f"循环 {project.loop_count} 次"
        self._log("info", f"开始运行「{project.name}」· {loop_desc} · 每轮间隔 {project.loop_interval:g} 秒")
        try:
            while not self._stop.is_set():
                self._checkpoint()
                try:
                    executor.run_steps(project.steps)
                except ProjectStopRequested:
                    self._log("info", "图像没有出现，按设置结束项目")
                    reason = "completed"
                    break
                except (SessionStopped, Cancelled):
                    reason = "stopped"
                    break
                except StepError as exc:
                    reason, error = "error", str(exc)
                    break
                except Exception as exc:  # keep the UI alive, report the real error
                    reason, error = "error", f"{type(exc).__name__}: {exc}"
                    break
                iterations += 1
                self.iterations = iterations
                if project.loop_mode == "count" and iterations >= max(1, project.loop_count):
                    reason = "completed"
                    break
                if project.loop_interval > 0:
                    try:
                        runtime.sleep(project.loop_interval)
                    except SessionStopped:
                        reason = "stopped"
                        break
            if self._stop.is_set():
                reason = "stopped"
        finally:
            try:
                self.input.release_all()
            except Exception:
                pass
            try:
                self.screen.close()
            except Exception:
                pass
            with self._cond:
                self._paused = False
            self.finish_reason = reason
            self.error = error
            if reason == "error":
                self._log("error", f"运行出错：{error}")
            elif reason == "stopped":
                self._log("info", f"已停止，共完成 {iterations} 轮")
            elif iterations > 0:
                self._log("info", f"运行完成，共完成 {iterations} 轮")
            self._emit(EngineEvent("finished", payload={
                "reason": reason, "error": error, "iterations": iterations,
            }))
