"""OpenCV template matching, deduplication and diagnostic frames."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import cv2
import numpy as np

from ..model import Step


@dataclass
class Hit:
    cx: int
    cy: int
    score: float
    template_index: int
    left: int
    top: int
    width: int
    height: int


def load_image_unicode(path: Path | str) -> np.ndarray | None:
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        if data.size == 0:
            return None
        return cv2.imdecode(data, cv2.IMREAD_COLOR)
    except (OSError, ValueError):
        return None


def _clip_region(region: Any, origin: tuple[int, int], width: int, height: int) -> tuple[int, int, int, int] | None:
    ox, oy = origin
    if region is None:
        return ox, oy, width, height
    try:
        rx, ry, rw, rh = (int(v) for v in region)
    except (TypeError, ValueError):
        return None
    x0 = max(rx, ox)
    y0 = max(ry, oy)
    x1 = min(rx + rw, ox + width)
    y1 = min(ry + rh, oy + height)
    if x1 - x0 <= 0 or y1 - y0 <= 0:
        return None
    return x0, y0, x1 - x0, y1 - y0


def _nms(hits: list[Hit], min_dist: float = 20.0) -> list[Hit]:
    kept: list[Hit] = []
    dist2 = min_dist * min_dist
    for hit in sorted(hits, key=lambda h: -h.score):
        if all((hit.cx - k.cx) ** 2 + (hit.cy - k.cy) ** 2 > dist2 for k in kept):
            kept.append(hit)
    return kept


def find_hits(
    frame: np.ndarray,
    templates: list[np.ndarray],
    regions: list[list[int]] | None,
    threshold: float,
    origin: tuple[int, int] = (0, 0),
    nms_dist: float = 20.0,
) -> list[Hit]:
    """Find every template in every region; return NMS-filtered hits by score."""
    if frame is None or not templates:
        return []
    if frame.ndim == 2:
        frame = cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR)
    fh, fw = frame.shape[:2]
    raw_regions: list[Any] = list(regions) if regions else [None]
    raw_hits: list[Hit] = []
    for region in raw_regions:
        clipped = _clip_region(region, origin, fw, fh)
        if clipped is None:
            continue
        rx, ry, rw, rh = clipped
        x0, y0 = rx - origin[0], ry - origin[1]
        roi = frame[y0:y0 + rh, x0:x0 + rw]
        for index, template in enumerate(templates):
            if template is None:
                continue
            th, tw = template.shape[:2]
            if th == 0 or tw == 0 or rh < th or rw < tw:
                continue
            try:
                result = cv2.matchTemplate(roi, template, cv2.TM_CCOEFF_NORMED)
                if result.size == 0:
                    continue
                result = np.nan_to_num(result, nan=-1.0, posinf=-1.0, neginf=-1.0)
                ys, xs = np.where(result >= threshold)
            except cv2.error:
                continue
            for py, px in zip(ys, xs):
                score = float(result[py, px])
                left = rx + int(px)
                top = ry + int(py)
                raw_hits.append(Hit(
                    cx=left + tw // 2,
                    cy=top + th // 2,
                    score=score,
                    template_index=index,
                    left=left, top=top, width=tw, height=th,
                ))
    return _nms(raw_hits, nms_dist)


def sort_hits_reading_order(hits: Iterable[Hit]) -> list[Hit]:
    return sorted(hits, key=lambda h: (h.top, h.left))


def annotate_frame(
    frame: np.ndarray,
    origin: tuple[int, int],
    region: Any,
    hits: list[Hit] | None = None,
) -> np.ndarray:
    """Draw the search region and matches on a copy of the BGR frame."""
    out = frame.copy()
    fh, fw = out.shape[:2]
    ox, oy = origin
    if region is not None:
        try:
            rx, ry, rw, rh = (int(v) for v in region)
            x0, y0 = rx - ox, ry - oy
            cv2.rectangle(out, (x0, y0), (x0 + rw, y0 + rh), (245, 166, 35), 2)
        except (TypeError, ValueError):
            pass
    for hit in hits or []:
        x0 = hit.left - ox
        y0 = hit.top - oy
        cv2.rectangle(out, (x0, y0), (x0 + hit.width, y0 + hit.height), (92, 107, 15), 2)
        label = f"{hit.score:.2f}"
        tx = max(4, x0)
        ty = max(16, y0 - 6)
        cv2.putText(out, label, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.52,
                    (255, 255, 255), 2, cv2.LINE_AA)
        cv2.putText(out, label, (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.52,
                    (92, 107, 15), 1, cv2.LINE_AA)
    return out


def encode_jpeg(frame: np.ndarray, quality: int = 78) -> bytes | None:
    try:
        ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
        if ok:
            return buf.tobytes()
    except cv2.error:
        pass
    return None


def step_templates(step: Step, project_dir: Path, cache: dict[str, tuple[float, np.ndarray]] | None = None) -> list[np.ndarray]:
    templates: list[np.ndarray] = []
    for rel in step.params.get("templates") or []:
        if not isinstance(rel, str):
            continue
        path = project_dir / rel
        try:
            mtime = path.stat().st_mtime
        except OSError as exc:
            raise FileNotFoundError(f"图片文件不存在：{rel}") from exc
        img = None
        if cache is not None:
            entry = cache.get(rel)
            if entry and entry[0] == mtime:
                img = entry[1]
        if img is None:
            img = load_image_unicode(path)
            if img is None:
                raise ValueError(f"图片无法读取：{rel}")
            if cache is not None:
                cache[rel] = (mtime, img)
        templates.append(img)
    if not templates:
        raise ValueError("图像条件块没有识别图片")
    return templates
