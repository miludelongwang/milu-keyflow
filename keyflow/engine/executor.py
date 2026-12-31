"""Recursive execution of steps, including image conditions with scoped hits."""
from __future__ import annotations

import random
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np

from .. import keymap
from ..model import Step
from . import ocr as ocr_mod
from . import vision
from .vision import Hit


class SessionStopped(Exception):
    pass


class ProjectStopRequested(Exception):
    """Raised by an image condition configured to end the project on a miss."""


class StepError(Exception):
    """A step failed in a way that should stop the project with an error."""


@dataclass
class ScreenFrame:
    image: np.ndarray
    origin: tuple[int, int] = (0, 0)


class ScreenSource:
    """Interface description for screenshot sources."""

    def grab(self) -> ScreenFrame:  # pragma: no cover - interface
        raise NotImplementedError

    def close(self) -> None:
        return None


class MssScreen(ScreenSource):
    def __init__(self) -> None:
        self._sct = None
        self._monitor = None

    def grab(self) -> ScreenFrame:
        try:
            import mss
        except Exception as exc:  # pragma: no cover - depends on host
            raise StepError(f"无法加载截图组件 mss：{exc}") from exc
        if self._sct is None:
            self._sct = mss.mss()
            monitors = self._sct.monitors
            if not monitors or int(monitors[0].get("width", 0)) <= 0:
                raise StepError("找不到可用的显示器")
            # Capture the whole virtual desktop so templates and regions on
            # secondary monitors are matched in the same physical coordinate
            # space that SendInput uses.
            self._monitor = dict(monitors[0])
        raw = self._sct.grab(self._monitor)
        import cv2
        bgra = np.asarray(raw)
        if bgra.ndim == 3 and bgra.shape[2] == 4:
            bgr = cv2.cvtColor(bgra, cv2.COLOR_BGRA2BGR)
        else:
            bgr = bgra[:, :, :3].copy()
        return ScreenFrame(bgr, (int(self._monitor.get("left", 0)), int(self._monitor.get("top", 0))))

    def close(self) -> None:
        if self._sct is not None:
            try:
                self._sct.close()
            except Exception:
                pass
            self._sct = None


class Runtime:
    """Interface for cooperative pause/stop used by the executor."""

    stop_event: Any

    def checkpoint(self) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def sleep(self, seconds: float) -> None:  # pragma: no cover - interface
        raise NotImplementedError


_LOGGER = Callable[..., None]


class Executor:
    def __init__(
        self,
        project_dir: Path,
        settings,
        screen: ScreenSource,
        input_backend,
        runtime: Runtime,
        log: _LOGGER,
    ) -> None:
        self.project_dir = Path(project_dir)
        self.settings = settings
        self.screen = screen
        self.input = input_backend
        self.runtime = runtime
        self.log = log
        self._template_cache: dict[str, tuple[float, np.ndarray]] = {}
        self._ocr = None

    # -------------------------------------------------------------- helpers
    def _log(self, level: str, message: str, step: Step | None = None,
             image: bytes | None = None, **extra: Any) -> None:
        payload: dict[str, Any] = dict(extra)
        if image is not None:
            payload["image"] = image
        self.log(level, message, step.id if step else None, payload)

    def _resolve(self, target: dict[str, Any] | None, bound: Any) -> tuple[int, int] | None:
        if target is None:
            return None
        kind = target.get("kind")
        if kind == "point":
            return int(target.get("x", 0)), int(target.get("y", 0))
        if kind in ("bound", "text_bound"):
            if bound is None:
                what = "图像" if kind == "bound" else "文字"
                raise StepError(f"这一步需要识别到的{what}位置，但当前不在对应的识别范围内")
            return int(round(bound.cx)) + int(target.get("dx", 0)), int(round(bound.cy)) + int(target.get("dy", 0))
        raise StepError("目标位置格式错误")

    # --------------------------------------------------------------- public
    def run_steps(self, steps: list[Step], bound: Any = None) -> None:
        for step in steps:
            if not step.enabled:
                continue
            self.runtime.checkpoint()
            self._run_step(step, bound)

    def _run_step(self, step: Step, bound: Any) -> None:
        params = step.params
        t = step.type
        if t == "click":
            pos = self._resolve(params.get("target"), bound)
            assert pos is not None
            self.input.move_to(*pos)
            self.input.click(params.get("button", "left"), int(params.get("clicks", 1)))
            self._log("info", f"点击{_button_cn(params.get('button'))}{'双击' if int(params.get('clicks', 1)) >= 2 else ''} ({pos[0]}, {pos[1]})", step)
        elif t == "move":
            pos = self._resolve(params.get("target"), bound)
            assert pos is not None
            self.input.move_to(*pos)
            self._log("info", f"移动到 ({pos[0]}, {pos[1]})", step)
        elif t == "drag":
            start = self._resolve(params.get("start"), bound)
            end = self._resolve(params.get("end"), bound)
            assert start is not None and end is not None
            self.input.drag(start, end, params.get("button", "left"),
                            float(params.get("duration", 0.5)), self.runtime.stop_event)
            self._log("info", f"拖拽 ({start[0]}, {start[1]}) → ({end[0]}, {end[1]})", step)
        elif t == "scroll":
            pos = self._resolve(params.get("target"), bound)
            if pos is not None:
                self.input.move_to(*pos)
            amount = int(params.get("amount", 0))
            self.input.scroll(amount)
            self._log("info", f"滚轮 {'向上' if amount > 0 else '向下'} {abs(amount)} 格", step)
        elif t == "mouse_down":
            pos = self._resolve(params.get("target"), bound)
            if pos is not None:
                self.input.move_to(*pos)
            self.input.mouse_down(params.get("button", "left"))
            self._log("info", f"按住{_button_cn(params.get('button'))}", step)
        elif t == "mouse_up":
            self.input.mouse_up(params.get("button", "left"))
            self._log("info", f"松开{_button_cn(params.get('button'))}", step)
        elif t == "key":
            key = str(params.get("key", ""))
            self.input.key_press(key)
            self._log("info", f"按键 {keymap.label(key)}", step)
        elif t == "hotkey":
            keys = [str(k) for k in (params.get("keys") or [])]
            self.input.hotkey(keys)
            self._log("info", f"组合键 {keymap.keys_label(keys)}", step)
        elif t == "text":
            text = str(params.get("text", ""))
            self.input.type_text(text, self.runtime.stop_event)
            preview = text.replace("\n", " ").replace("\r", " ")
            if len(preview) > 24:
                preview = preview[:24] + "…"
            self._log("info", f"输入文本 “{preview}”", step)
        elif t == "key_down":
            key = str(params.get("key", ""))
            self.input.key_down(key)
            self._log("info", f"按住 {keymap.label(key)}", step)
        elif t == "key_up":
            key = str(params.get("key", ""))
            self.input.key_up(key)
            self._log("info", f"松开 {keymap.label(key)}", step)
        elif t == "wait":
            seconds = float(params.get("seconds", 0))
            if seconds > 0:
                self.runtime.sleep(seconds)
        elif t == "random_wait":
            lo, hi = float(params.get("min", 0)), float(params.get("max", 0))
            seconds = random.uniform(lo, max(lo, hi))
            if seconds > 0:
                self.runtime.sleep(seconds)
        elif t == "image":
            self._run_image(step, bound)
        elif t == "ocr":
            self._run_ocr(step, bound)
        elif t == "repeat":
            count = int(params.get("count", 1))
            interval = float(params.get("interval", 0))
            self._log("info", f"进入重复块：{count} 次", step)
            for i in range(count):
                self.runtime.checkpoint()
                self.run_steps(step.children, bound)
                if i + 1 < count and interval > 0:
                    self.runtime.sleep(interval)
        else:
            raise StepError(f"未知步骤类型：{t}")

    # ---------------------------------------------------------------- image
    def _run_image(self, step: Step, outer_bound: Any) -> None:
        p = step.params
        try:
            templates = vision.step_templates(step, self.project_dir, self._template_cache)
        except (FileNotFoundError, ValueError) as exc:
            raise StepError(str(exc)) from exc
        threshold = float(p.get("threshold", 0.9))
        timeout = max(0.0, float(p.get("timeout", 0.0)))
        region = p.get("region")
        regions = [list(region)] if region else None
        multi = bool(p.get("multi", False))
        on_miss = p.get("on_miss", "continue")
        scan_interval = max(0.02, float(getattr(self.settings, "scan_interval", 0.1)))
        deadline = time.monotonic() + timeout
        last_frame: ScreenFrame | None = None
        last_hits: list[Hit] = []
        capture_warned = False

        while True:
            self.runtime.checkpoint()
            frame: ScreenFrame | None = None
            try:
                frame = self.screen.grab()
                last_frame = frame
            except Exception as exc:
                if not capture_warned:
                    capture_warned = True
                    self._log("warning", f"截图失败，正在重试：{exc}", step)
            if frame is not None:
                try:
                    hits = vision.find_hits(frame.image, templates, regions, threshold, frame.origin)
                except Exception as exc:
                    raise StepError(f"图像匹配出错：{exc}") from exc
                last_hits = hits
                if hits:
                    if multi:
                        chosen = vision.sort_hits_reading_order(hits)
                    else:
                        chosen = [max(hits, key=lambda h: h.score)]
                    for hit in chosen:
                        self._log(
                            "info",
                            f"识别到图像 · 置信度 {hit.score:.2f} · ({hit.cx}, {hit.cy})",
                            step, highlight=True,
                        )
                        self.run_steps(step.children, hit)
                    return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            self.runtime.sleep(min(scan_interval, remaining))

        # Miss: keep an annotated frame for diagnosis.
        image_bytes: bytes | None = None
        if last_frame is not None:
            try:
                annotated = vision.annotate_frame(last_frame.image, last_frame.origin, region, last_hits)
                image_bytes = vision.encode_jpeg(annotated)
            except Exception:
                image_bytes = None
        message = "没有找到识别图片"
        if timeout > 0:
            message = f"等待 {timeout:g} 秒后仍未找到识别图片"
        self._log("warning" if on_miss == "continue" else "error", message, step, image=image_bytes)
        if on_miss == "stop":
            raise ProjectStopRequested(message)

    # ------------------------------------------------------------------ OCR
    def _run_ocr(self, step: Step, outer_bound: Any) -> None:
        p = step.params
        target = str(p.get("text", "")).strip()
        if not target:
            raise StepError("文字识别没有填写要查找的文字")
        match = str(p.get("match", "contains"))
        ignore_case = bool(p.get("ignore_case", True))
        region = p.get("region")
        timeout = max(0.0, float(p.get("timeout", 0.0)))
        multi = bool(p.get("multi", False))
        on_miss = p.get("on_miss", "continue")
        scan_interval = max(0.02, float(getattr(self.settings, "scan_interval", 0.1)))
        if self._ocr is None:
            self._ocr = ocr_mod.WindowsOcr()
        deadline = time.monotonic() + timeout
        last_frame: ScreenFrame | None = None
        last_text = ""
        last_lines: list[ocr_mod.OcrLine] = []
        capture_warned = False

        while True:
            self.runtime.checkpoint()
            frame: ScreenFrame | None = None
            try:
                frame = self.screen.grab()
                last_frame = frame
            except Exception as exc:
                if not capture_warned:
                    capture_warned = True
                    self._log("warning", f"截图失败，正在重试：{exc}", step)
            if frame is not None:
                try:
                    result = self._ocr.recognize(frame.image, region, frame.origin)
                except ocr_mod.OcrUnavailable as exc:
                    raise StepError(f"文字识别不可用：{exc}") from exc
                except Exception as exc:
                    raise StepError(f"文字识别出错：{exc}") from exc
                last_text = result.text
                last_lines = result.lines
                matches = ocr_mod.find_text_matches(result.lines, target, match, ignore_case)
                if matches:
                    chosen = matches if multi else [matches[0]]
                    for hit in chosen:
                        self._log(
                            "info",
                            f"识别到文字“{hit.text}”· ({int(round(hit.cx))}, {int(round(hit.cy))})",
                            step, highlight=True,
                        )
                        self.run_steps(step.children, hit)
                    return
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            self.runtime.sleep(min(scan_interval, remaining))

        # Miss: keep an annotated frame and a snippet of what OCR did read.
        image_bytes: bytes | None = None
        if last_frame is not None:
            try:
                annotated = ocr_mod.annotate_ocr_frame(
                    last_frame.image, last_frame.origin, region, last_lines,
                )
                image_bytes = vision.encode_jpeg(annotated)
            except Exception:
                image_bytes = None
        if timeout > 0:
            message = f"等待 {timeout:g} 秒后仍未找到文字“{target}”"
        else:
            message = f"没有找到文字“{target}”"
        snippet = " ".join(last_text.split())
        if snippet:
            if len(snippet) > 60:
                snippet = snippet[:60] + "…"
            message += f"；识别到：{snippet}"
        else:
            message += "；未识别到任何文字"
        self._log("warning" if on_miss == "continue" else "error", message, step, image=image_bytes)
        if on_miss == "stop":
            raise ProjectStopRequested(message)


def _button_cn(button: Any) -> str:
    return {"left": "左键", "right": "右键", "middle": "中键"}.get(button, "左键")
