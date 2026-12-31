"""Offline text recognition using the OCR engine built into Windows 10/11."""
from __future__ import annotations

import asyncio
import re
import threading
from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

_WHITESPACE = re.compile(r"\s+", re.UNICODE)


class OcrUnavailable(RuntimeError):
    """The Windows OCR component or a usable language pack is missing."""


@dataclass
class OcrWord:
    text: str
    left: float
    top: float
    width: float
    height: float


@dataclass
class OcrLine:
    text: str
    words: list[OcrWord] = field(default_factory=list)


@dataclass
class OcrResult:
    lines: list[OcrLine] = field(default_factory=list)
    text: str = ""
    scale: float = 1.0


@dataclass
class OcrMatch:
    text: str
    line_text: str
    left: float
    top: float
    width: float
    height: float

    @property
    def cx(self) -> float:
        return self.left + self.width / 2.0

    @property
    def cy(self) -> float:
        return self.top + self.height / 2.0


def _normalize(text: str, ignore_case: bool) -> str:
    cleaned = _WHITESPACE.sub("", str(text))
    return cleaned.casefold() if ignore_case else cleaned


def find_text_matches(lines: list[OcrLine], target: str, match: str = "contains",
                      ignore_case: bool = True) -> list[OcrMatch]:
    """Find target text in OCR lines; whitespace is ignored while matching.

    For each hit the union of the bounding boxes of the covered words is
    returned, so the center lands on the matched text rather than on a whole
    unrelated part of the line.
    """
    wanted = _normalize(target, ignore_case)
    if not wanted:
        return []
    results: list[OcrMatch] = []
    for line in lines:
        spans: list[tuple[int, int, OcrWord]] = []
        pieces: list[str] = []
        cursor = 0
        for word in line.words:
            normalized = _normalize(word.text, ignore_case)
            if not normalized:
                continue
            pieces.append(normalized)
            spans.append((cursor, cursor + len(normalized), word))
            cursor += len(normalized)
        haystack = "".join(pieces)
        if not haystack:
            continue
        if match == "exact":
            if haystack != wanted:
                continue
            starts = [0]
        else:
            starts = []
            search_from = 0
            step = max(1, len(wanted))
            while True:
                found = haystack.find(wanted, search_from)
                if found < 0:
                    break
                starts.append(found)
                search_from = found + step
        for start in starts:
            end = start + len(wanted)
            covered = [word for a, b, word in spans if b > start and a < end]
            if not covered:
                continue
            left = min(w.left for w in covered)
            top = min(w.top for w in covered)
            right = max(w.left + w.width for w in covered)
            bottom = max(w.top + w.height for w in covered)
            label = target.strip() if match != "exact" else line.text.strip()
            results.append(OcrMatch(
                text=label, line_text=line.text.strip(),
                left=left, top=top, width=right - left, height=bottom - top,
            ))
    results.sort(key=lambda m: (m.top, m.left))
    return results


def annotate_ocr_frame(frame_bgr: np.ndarray, origin: tuple[int, int],
                       region: list[int] | None,
                       lines: list[OcrLine] | None = None) -> np.ndarray:
    """Mark the searched region and every OCR word box for diagnostics."""
    out = frame_bgr.copy()
    ox, oy = int(origin[0]), int(origin[1])
    if region is not None:
        try:
            rx, ry, rw, rh = (int(v) for v in region)
            cv2.rectangle(out, (rx - ox, ry - oy), (rx - ox + rw, ry - oy + rh),
                          (35, 166, 245), 2)
        except (TypeError, ValueError):
            pass
    for line in lines or []:
        for word in line.words:
            x0 = int(round(word.left - ox))
            y0 = int(round(word.top - oy))
            x1 = int(round(word.left + word.width - ox))
            y1 = int(round(word.top + word.height - oy))
            cv2.rectangle(out, (x0, y0), (x1, y1), (92, 107, 15), 1)
    return out


async def _recognize_async(data: bytes, width: int, height: int, engine):
    from winrt.windows.graphics.imaging import (
        BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap,
    )
    from winrt.windows.storage.streams import DataWriter

    writer = DataWriter()
    writer.write_bytes(data)
    buffer = writer.detach_buffer()
    bitmap = SoftwareBitmap.create_copy_from_buffer(
        buffer, BitmapPixelFormat.BGRA8, width, height, BitmapAlphaMode.PREMULTIPLIED,
    )
    return await engine.recognize_async(bitmap)


class WindowsOcr:
    """Lazy wrapper around Windows.Media.Ocr.

    The engine is created on first use, inside the thread that runs the
    project, and reused for every scan of that session.
    """

    def __init__(self) -> None:
        self._engine = None
        self._lock = threading.Lock()
        self.language_tag: str | None = None

    @staticmethod
    def available_languages() -> list[str]:
        try:
            from winrt.windows.media.ocr import OcrEngine
            return [str(lang.language_tag) for lang in OcrEngine.available_recognizer_languages]
        except Exception:
            return []

    def ensure_ready(self):
        with self._lock:
            if self._engine is not None:
                return self._engine
            try:
                from winrt.windows.globalization import Language
                from winrt.windows.media.ocr import OcrEngine
            except Exception as exc:
                raise OcrUnavailable(
                    "Windows 文字识别组件不可用（缺少 WinRT OCR 绑定）。"
                    "请运行 pip install -r requirements.txt 后重试。"
                ) from exc
            try:
                tags = [str(lang.language_tag) for lang in OcrEngine.available_recognizer_languages]
            except Exception as exc:
                raise OcrUnavailable(f"无法读取 Windows 文字识别语言：{exc}") from exc
            if not tags:
                raise OcrUnavailable(
                    "Windows 没有安装任何文字识别语言。请在“设置 → 时间和语言 → 语言”中"
                    "为中文或英文安装“光学字符识别”功能后重试。"
                )
            # Prefer Simplified Chinese (it also reads Latin text), then the
            # user's profile languages, then English and anything else.
            ordered: list[str] = [t for t in tags if t.lower().startswith("zh")]
            ordered += [t for t in tags if t.lower().startswith("en") and t not in ordered]
            ordered += [t for t in tags if t not in ordered]
            for tag in ordered:
                try:
                    engine = OcrEngine.try_create_from_language(Language(tag))
                except Exception:
                    engine = None
                if engine is not None:
                    self._engine = engine
                    self.language_tag = tag
                    return engine
            raise OcrUnavailable("Windows 的文字识别引擎无法启动，请检查系统 OCR 语言包。")

    def recognize(self, frame_bgr: np.ndarray, region: list[int] | None = None,
                  origin: tuple[int, int] = (0, 0)) -> OcrResult:
        engine = self.ensure_ready()
        if frame_bgr is None or frame_bgr.size == 0:
            return OcrResult()
        frame_h, frame_w = frame_bgr.shape[:2]
        ox, oy = int(origin[0]), int(origin[1])
        if region is not None:
            try:
                rx, ry, rw, rh = (int(v) for v in region)
            except (TypeError, ValueError):
                return OcrResult()
            x0 = max(0, rx - ox)
            y0 = max(0, ry - oy)
            x1 = min(frame_w, rx - ox + rw)
            y1 = min(frame_h, ry - oy + rh)
        else:
            x0, y0, x1, y1 = 0, 0, frame_w, frame_h
        if x1 - x0 < 2 or y1 - y0 < 2:
            return OcrResult()
        crop = frame_bgr[y0:y1, x0:x1]
        global_x, global_y = ox + x0, oy + y0
        cw, ch = x1 - x0, y1 - y0
        scale = 1.0
        # Small crops get a modest upscale so 12-16 px UI text is recognized
        # more reliably. Full-screen crops stay at native resolution.
        if max(cw, ch) <= 900 and min(cw, ch) >= 16:
            scale = 2.0
        if scale != 1.0:
            processed = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        else:
            processed = crop
        bgra = cv2.cvtColor(processed, cv2.COLOR_BGR2BGRA)
        ph, pw = bgra.shape[:2]
        raw = asyncio.run(_recognize_async(bgra.tobytes(), pw, ph, engine))
        lines: list[OcrLine] = []
        for line in raw.lines:
            words: list[OcrWord] = []
            for word in line.words:
                rect = word.bounding_rect
                words.append(OcrWord(
                    text=str(word.text),
                    left=global_x + float(rect.x) / scale,
                    top=global_y + float(rect.y) / scale,
                    width=float(rect.width) / scale,
                    height=float(rect.height) / scale,
                ))
            lines.append(OcrLine(text=str(line.text), words=words))
        return OcrResult(lines=lines, text=str(raw.text), scale=scale)


def scan_text(frame_bgr: np.ndarray, ocr: WindowsOcr, target: str,
              match: str = "contains", ignore_case: bool = True,
              region: list[int] | None = None, origin: tuple[int, int] = (0, 0),
              ) -> tuple[list[OcrMatch], OcrResult]:
    """Convenience helper used by the engine and tests."""
    result = ocr.recognize(frame_bgr, region, origin)
    return find_text_matches(result.lines, target, match, ignore_case), result
