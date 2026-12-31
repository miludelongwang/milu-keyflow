"""Validation shared by the live editor and by the engine before a run."""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import keymap
from .model import (
    Project, Step, WorkspaceSettings, iter_tree,
)

MAX_BLOCK_DEPTH = 4
BUTTONS = ("left", "right", "middle")
MAX_SECONDS = 86400.0


@dataclass
class Issue:
    step_id: str | None
    message: str
    field: str = ""


def issue(step_id: str | None, message: str, field: str = "") -> Issue:
    return Issue(step_id, message, field)


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(n):
        return None
    return n


def _integer(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        if isinstance(value, float) and not value.is_integer():
            return None
        return int(value)
    except (TypeError, ValueError):
        return None


def _asset_ok(project_dir: Path, rel: Any) -> tuple[bool, Path | None]:
    if not isinstance(rel, str) or not rel.strip():
        return False, None
    rel_path = Path(rel)
    if rel_path.is_absolute() or ".." in rel_path.parts:
        return False, None
    candidate = (project_dir / rel_path).resolve()
    try:
        candidate.relative_to(project_dir.resolve())
    except ValueError:
        return False, None
    return candidate.is_file(), candidate


def _image_size(path: Path) -> tuple[int, int] | None:
    try:
        import cv2
        import numpy as np
        data = np.fromfile(str(path), dtype=np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if img is None:
            return None
        return int(img.shape[1]), int(img.shape[0])
    except Exception:
        return None


def _target_issue(step_id: str, name: str, target: Any, *,
                  required: bool, bound_kind: str | None,
                  screen_bounds: tuple[int, int, int, int] | None) -> Issue | None:
    if target is None:
        if required:
            return issue(step_id, "还没有选择目标位置", name)
        return None
    if not isinstance(target, dict):
        return issue(step_id, "目标位置格式错误", name)
    kind = target.get("kind")
    if kind == "point":
        x, y = _integer(target.get("x")), _integer(target.get("y"))
        if x is None or y is None:
            return issue(step_id, "坐标必须是整数", name)
        if screen_bounds:
            left, top, width, height = screen_bounds
            if not (left <= x < left + width and top <= y < top + height):
                return issue(step_id, f"坐标 ({x}, {y}) 超出屏幕范围", name)
        return None
    if kind in ("bound", "text_bound"):
        required_kind = "image" if kind == "bound" else "text"
        if bound_kind != required_kind:
            if required_kind == "image":
                return issue(step_id, "“识别到的图像”只能放在图像条件块内使用", name)
            return issue(step_id, "“识别到的文字”只能放在文字识别块内使用", name)
        dx, dy = _integer(target.get("dx")), _integer(target.get("dy"))
        if dx is None or dy is None:
            return issue(step_id, "偏移量必须是整数", name)
        return None
    return issue(step_id, "目标位置格式错误", name)


def _validate_target(step: Step, name: str, target: Any, **kwargs) -> list[Issue]:
    found = _target_issue(step.id, name, target, **kwargs)
    return [found] if found else []


def _validate_step(step: Step, depth: int, bound_kind: str | None, project_dir: Path,
                   screen_bounds: tuple[int, int, int, int] | None) -> list[Issue]:
    out: list[Issue] = []
    if not step.enabled:
        return out
    p = step.params
    sid = step.id
    t = step.type

    if t == "click":
        if p.get("button") not in BUTTONS:
            out.append(issue(sid, "鼠标按键无效", "button"))
        if _integer(p.get("clicks")) not in (1, 2):
            out.append(issue(sid, "点击次数只能是单击或双击", "clicks"))
        out += _validate_target(step, "target", p.get("target"), required=True,
                                bound_kind=bound_kind, screen_bounds=screen_bounds)
    elif t == "move":
        out += _validate_target(step, "target", p.get("target"), required=True,
                                bound_kind=bound_kind, screen_bounds=screen_bounds)
    elif t == "drag":
        out += _validate_target(step, "start", p.get("start"), required=True,
                                bound_kind=bound_kind, screen_bounds=screen_bounds)
        out += _validate_target(step, "end", p.get("end"), required=True,
                                bound_kind=bound_kind, screen_bounds=screen_bounds)
        duration = _number(p.get("duration"))
        if duration is None or duration <= 0 or duration > MAX_SECONDS:
            out.append(issue(sid, "拖拽持续时间必须大于 0 且不超过 86400 秒", "duration"))
    elif t == "scroll":
        amount = _integer(p.get("amount"))
        if amount is None or amount == 0 or abs(amount) > 100:
            out.append(issue(sid, "滚动格数必须是 -100 到 100 之间的非零整数", "amount"))
        out += _validate_target(step, "target", p.get("target"), required=False,
                                bound_kind=bound_kind, screen_bounds=screen_bounds)
    elif t == "mouse_down":
        if p.get("button") not in BUTTONS:
            out.append(issue(sid, "鼠标按键无效", "button"))
        out += _validate_target(step, "target", p.get("target"), required=False,
                                bound_kind=bound_kind, screen_bounds=screen_bounds)
    elif t == "mouse_up":
        if p.get("button") not in BUTTONS:
            out.append(issue(sid, "鼠标按键无效", "button"))
    elif t in ("key", "key_down", "key_up"):
        key = str(p.get("key") or "")
        if not keymap.is_supported_key(key):
            out.append(issue(sid, "不支持这个按键", "key"))
    elif t == "hotkey":
        keys = p.get("keys")
        if not isinstance(keys, list) or not keys:
            out.append(issue(sid, "还没有设置组合键", "keys"))
        else:
            norm = [str(k) for k in keys]
            if any(not keymap.is_supported_key(k) for k in norm):
                out.append(issue(sid, "组合键中包含不支持的按键", "keys"))
            elif len(norm) > 1 and not all(keymap.is_modifier(k) for k in norm[:-1]):
                out.append(issue(sid, "组合键只能由修饰键加一个主键组成", "keys"))
            elif keymap.is_modifier(norm[-1]) and len(norm) > 1:
                out.append(issue(sid, "组合键需要一个非修饰键作为主键", "keys"))
    elif t == "text":
        text = p.get("text")
        if not isinstance(text, str) or text == "":
            out.append(issue(sid, "请输入要输入的文本", "text"))
    elif t == "wait":
        seconds = _number(p.get("seconds"))
        if seconds is None or seconds < 0 or seconds > MAX_SECONDS:
            out.append(issue(sid, "等待时间必须在 0 到 86400 秒之间", "seconds"))
    elif t == "random_wait":
        lo, hi = _number(p.get("min")), _number(p.get("max"))
        if lo is None or hi is None or lo < 0 or hi > MAX_SECONDS:
            out.append(issue(sid, "随机等待时间必须在 0 到 86400 秒之间", "min"))
        elif lo > hi:
            out.append(issue(sid, "最短等待时间不能大于最长等待时间", "max"))
    elif t == "image":
        templates = p.get("templates")
        if not isinstance(templates, list) or not templates:
            out.append(issue(sid, "还没有识别图片，请先框选或选择一张图片", "templates"))
            templates = []
        sizes: list[tuple[int, int]] = []
        for rel in templates:
            ok, path = _asset_ok(project_dir, rel)
            if not ok or path is None:
                out.append(issue(sid, f"图片文件不存在：{rel}", "templates"))
                continue
            size = _image_size(path)
            if size is None:
                out.append(issue(sid, f"图片无法读取：{Path(str(rel)).name}", "templates"))
                continue
            sizes.append(size)
        region = p.get("region")
        if region is not None:
            if not isinstance(region, (list, tuple)) or len(region) != 4 or any(
                    _integer(v) is None for v in region):
                out.append(issue(sid, "识别范围格式错误", "region"))
            else:
                rx, ry, rw, rh = (int(v) for v in region)
                if rw <= 0 or rh <= 0:
                    out.append(issue(sid, "识别范围必须大于 0", "region"))
                elif sizes and any(rw < w or rh < h for w, h in sizes):
                    out.append(issue(sid, "识别范围不能小于模板图片", "region"))
        threshold = _number(p.get("threshold"))
        if threshold is None or not (0.5 <= threshold <= 1.0):
            out.append(issue(sid, "相似度阈值必须在 0.50 到 1.00 之间", "threshold"))
        timeout = _number(p.get("timeout"))
        if timeout is None or timeout < 0 or timeout > MAX_SECONDS:
            out.append(issue(sid, "最长等待时间必须在 0 到 86400 秒之间", "timeout"))
        if p.get("on_miss") not in ("continue", "stop"):
            out.append(issue(sid, "找不到图片时的处理方式无效", "on_miss"))
        if not isinstance(p.get("multi"), bool):
            out.append(issue(sid, "全部命中的设置无效", "multi"))
        if depth > MAX_BLOCK_DEPTH:
            out.append(issue(sid, f"嵌套最多 {MAX_BLOCK_DEPTH} 层", "children"))
        else:
            for child in step.children:
                out += _validate_step(child, depth + 1, "image", project_dir, screen_bounds)
    elif t == "ocr":
        if not isinstance(p.get("text"), str) or not p.get("text").strip():
            out.append(issue(sid, "请输入要查找的文字", "text"))
        if p.get("match") not in ("contains", "exact"):
            out.append(issue(sid, "文字匹配方式无效", "match"))
        if not isinstance(p.get("ignore_case"), bool):
            out.append(issue(sid, "忽略大小写设置无效", "ignore_case"))
        region = p.get("region")
        if region is not None:
            if not isinstance(region, (list, tuple)) or len(region) != 4 or any(
                    _integer(v) is None for v in region):
                out.append(issue(sid, "识别范围格式错误", "region"))
            else:
                rx, ry, rw, rh = (int(v) for v in region)
                if rw <= 0 or rh <= 0:
                    out.append(issue(sid, "识别范围必须大于 0", "region"))
        timeout = _number(p.get("timeout"))
        if timeout is None or timeout < 0 or timeout > MAX_SECONDS:
            out.append(issue(sid, "最长等待时间必须在 0 到 86400 秒之间", "timeout"))
        if p.get("on_miss") not in ("continue", "stop"):
            out.append(issue(sid, "找不到文字时的处理方式无效", "on_miss"))
        if not isinstance(p.get("multi"), bool):
            out.append(issue(sid, "全部匹配的设置无效", "multi"))
        if depth > MAX_BLOCK_DEPTH:
            out.append(issue(sid, f"嵌套最多 {MAX_BLOCK_DEPTH} 层", "children"))
        else:
            for child in step.children:
                out += _validate_step(child, depth + 1, "text", project_dir, screen_bounds)
    elif t == "repeat":
        count = _integer(p.get("count"))
        if count is None or count < 1 or count > 9999:
            out.append(issue(sid, "重复次数必须在 1 到 9999 之间", "count"))
        interval = _number(p.get("interval"))
        if interval is None or interval < 0 or interval > MAX_SECONDS:
            out.append(issue(sid, "重复间隔必须在 0 到 86400 秒之间", "interval"))
        if depth > MAX_BLOCK_DEPTH:
            out.append(issue(sid, f"嵌套最多 {MAX_BLOCK_DEPTH} 层", "children"))
        else:
            for child in step.children:
                out += _validate_step(child, depth + 1, bound_kind, project_dir, screen_bounds)
    else:
        out.append(issue(sid, f"未知的步骤类型：{t}", "type"))
    return out


def _norm_hotkey(text: str) -> tuple[str, ...]:
    return keymap.hotkey_to_tokens(text) if text else ()


def validate_project(
    project: Project,
    project_dir: Path,
    settings: WorkspaceSettings | None = None,
    other_hotkeys: dict[tuple[str, ...], str] | None = None,
    screen_bounds: tuple[int, int, int, int] | None = None,
) -> list[Issue]:
    issues: list[Issue] = []
    project_dir = Path(project_dir)

    if project.loop_mode not in ("forever", "count"):
        issues.append(issue(None, "循环方式无效", "loop_mode"))
    if project.loop_mode == "count":
        if not isinstance(project.loop_count, int) or project.loop_count < 1 or project.loop_count > 999999:
            issues.append(issue(None, "循环次数必须是 1 到 999999 之间的整数", "loop_count"))
    if not math.isfinite(project.loop_interval) or project.loop_interval < 0 or project.loop_interval > MAX_SECONDS:
        issues.append(issue(None, "循环间隔必须在 0 到 86400 秒之间", "loop_interval"))
    if not math.isfinite(project.countdown) or project.countdown < 0 or project.countdown > 10:
        issues.append(issue(None, "启动倒计时必须在 0 到 10 秒之间", "countdown"))

    # Start hotkey checks
    hk = (project.start_hotkey or "").strip()
    if hk:
        if not keymap.hotkey_valid(hk):
            issues.append(issue(None, "启动热键格式无效", "start_hotkey"))
        else:
            tokens = _norm_hotkey(hk)
            if tokens == ("f8",):
                issues.append(issue(None, "F8 是结束录制的专用热键，不能用作启动热键", "start_hotkey"))
            if settings:
                if tokens == _norm_hotkey(settings.global_start_hotkey) or tokens == _norm_hotkey(settings.global_stop_hotkey):
                    issues.append(issue(None, "启动热键与全局热键冲突", "start_hotkey"))
            if other_hotkeys:
                for other_tokens, other_name in other_hotkeys.items():
                    if other_tokens and tuple(other_tokens) == tokens:
                        issues.append(issue(None, f"启动热键与项目「{other_name}」冲突", "start_hotkey"))

    if not project.steps:
        issues.append(issue(None, "还没有步骤，请添加步骤或录制一段操作"))
    else:
        enabled_exists = False
        for step, _, _, _ in iter_tree(project.steps):
            if step.enabled:
                enabled_exists = True
                break
        if not enabled_exists:
            issues.append(issue(None, "所有步骤都已停用，请启用至少一个步骤"))
        for top in project.steps:
            issues += _validate_step(top, 1, None, project_dir, screen_bounds)
    return issues


def issues_by_step(issues: list[Issue]) -> dict[str, list[Issue]]:
    out: dict[str, list[Issue]] = {}
    for item in issues:
        if item.step_id:
            out.setdefault(item.step_id, []).append(item)
    return out


def first_step_issue(issues: list[Issue]) -> Issue | None:
    for item in issues:
        if item.step_id:
            return item
    return None
