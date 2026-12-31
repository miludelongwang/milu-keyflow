"""Typed project model for KeyFlow. The UI edits these objects; JSON is only
produced and consumed by the methods below."""
from __future__ import annotations

import copy
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Iterator

from . import keymap

SCHEMA_VERSION = 2
APP_NAME = "迷路的keyflow"
APP_VERSION = "1.1.2"

STEP_TYPES = [
    "click", "move", "drag", "scroll", "mouse_down", "mouse_up",
    "key", "hotkey", "text", "key_down", "key_up",
    "wait", "random_wait", "image", "ocr", "repeat",
]

BOUND_BLOCKS = {"image", "ocr"}
BLOCK_TYPES = {"image", "ocr", "repeat"}

TYPE_TITLES = {
    "click": "点击鼠标", "move": "移动鼠标", "drag": "拖拽", "scroll": "滚动滚轮",
    "mouse_down": "按住鼠标", "mouse_up": "松开鼠标",
    "key": "按键", "hotkey": "组合键", "text": "输入文本",
    "key_down": "按住按键", "key_up": "松开按键",
    "wait": "等待", "random_wait": "随机等待", "image": "图像条件",
    "ocr": "文字识别", "repeat": "重复块",
}


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def point(x: int = 0, y: int = 0) -> dict[str, Any]:
    return {"kind": "point", "x": int(x), "y": int(y)}


def bound(dx: int = 0, dy: int = 0) -> dict[str, Any]:
    return {"kind": "bound", "dx": int(dx), "dy": int(dy)}


def text_bound(dx: int = 0, dy: int = 0) -> dict[str, Any]:
    return {"kind": "text_bound", "dx": int(dx), "dy": int(dy)}


def default_params(kind: str) -> dict[str, Any]:
    if kind == "click":
        return {"target": point(400, 300), "button": "left", "clicks": 1}
    if kind == "move":
        return {"target": point(400, 300)}
    if kind == "drag":
        return {"start": point(400, 300), "end": point(600, 300), "duration": 0.5}
    if kind == "scroll":
        return {"amount": -3, "target": None}
    if kind == "mouse_down":
        return {"button": "left", "target": None}
    if kind == "mouse_up":
        return {"button": "left"}
    if kind == "key":
        return {"key": "space"}
    if kind == "hotkey":
        return {"keys": ["ctrl", "c"]}
    if kind == "text":
        return {"text": ""}
    if kind in ("key_down", "key_up"):
        return {"key": "a"}
    if kind == "wait":
        return {"seconds": 0.5}
    if kind == "random_wait":
        return {"min": 0.3, "max": 0.8}
    if kind == "image":
        return {
            "templates": [],
            "region": None,
            "threshold": 0.9,
            "timeout": 5.0,
            "on_miss": "continue",
            "multi": False,
        }
    if kind == "ocr":
        return {
            "text": "",
            "match": "contains",
            "ignore_case": True,
            "region": None,
            "timeout": 5.0,
            "on_miss": "continue",
            "multi": False,
        }
    if kind == "repeat":
        return {"count": 3, "interval": 0.0}
    raise KeyError(kind)


@dataclass
class Step:
    type: str
    id: str = field(default_factory=new_id)
    enabled: bool = True
    params: dict[str, Any] = field(default_factory=dict)
    children: list["Step"] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.params:
            self.params = default_params(self.type)
        else:
            base = default_params(self.type)
            merged = copy.deepcopy(base)
            merged.update(self.params)
            self.params = merged

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": self.id, "type": self.type, "enabled": bool(self.enabled),
            "params": copy.deepcopy(self.params),
        }
        if self.type in BLOCK_TYPES or self.children:
            data["children"] = [c.to_dict() for c in self.children]
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Step":
        if not isinstance(data, dict) or data.get("type") not in STEP_TYPES:
            raise ValueError(f"未知的步骤类型: {data.get('type')!r}")
        step = cls(
            type=data["type"],
            id=str(data.get("id") or new_id()),
            enabled=bool(data.get("enabled", True)),
            params=copy.deepcopy(data.get("params") or {}),
        )
        if step.type in BLOCK_TYPES:
            step.children = [cls.from_dict(c) for c in (data.get("children") or [])]
        else:
            step.children = []
        return step

    def clone(self, fresh_ids: bool = False) -> "Step":
        step = Step.from_dict(self.to_dict())
        if fresh_ids:
            step.renew_ids()
        return step

    def renew_ids(self) -> None:
        self.id = new_id()
        for child in self.children:
            child.renew_ids()


def make_step(kind: str, params: dict[str, Any] | None = None,
              children: list[Step] | None = None) -> Step:
    step = Step(type=kind, params=params or {})
    if children and kind in BLOCK_TYPES:
        step.children = children
    return step


@dataclass
class Project:
    id: str = field(default_factory=new_id)
    name: str = "未命名脚本"
    loop_mode: str = "forever"          # forever | count
    loop_count: int = 1
    loop_interval: float = 1.0
    start_hotkey: str = ""              # QKeySequence portable text, e.g. "F1"
    countdown: float = 3.0
    hide_to_tray: bool = False
    steps: list[Step] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "id": self.id,
            "name": self.name,
            "loop_mode": self.loop_mode,
            "loop_count": int(self.loop_count),
            "loop_interval": float(self.loop_interval),
            "start_hotkey": self.start_hotkey,
            "countdown": float(self.countdown),
            "hide_to_tray": bool(self.hide_to_tray),
            "steps": [s.to_dict() for s in self.steps],
            "created_at": float(self.created_at),
            "updated_at": float(self.updated_at),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Project":
        if not isinstance(data, dict):
            raise ValueError("项目文件格式错误")
        raw_steps = data.get("steps") or []
        steps = [Step.from_dict(s) for s in raw_steps]
        loop_mode = data.get("loop_mode", "forever")
        if loop_mode not in ("forever", "count"):
            loop_mode = "forever"
        raw_version = _to_int(data.get("schema_version"), 1)
        # v1 defaulted to hiding in the tray. Migrate old projects to the new
        # default (minimize to taskbar) once; users can still opt back in.
        if raw_version < 2:
            hide_to_tray = False
        else:
            hide_to_tray = bool(data.get("hide_to_tray", False))
        project = cls(
            id=str(data.get("id") or new_id()),
            name=str(data.get("name") or "未命名脚本"),
            loop_mode=loop_mode,
            loop_count=max(1, _to_int(data.get("loop_count"), 1)),
            loop_interval=max(0.0, _to_float(data.get("loop_interval"), 1.0)),
            start_hotkey=str(data.get("start_hotkey") or ""),
            countdown=max(0.0, _to_float(data.get("countdown"), 3.0)),
            hide_to_tray=hide_to_tray,
            steps=steps,
            created_at=_to_float(data.get("created_at"), time.time()),
            updated_at=_to_float(data.get("updated_at"), time.time()),
        )
        return project

    def clone(self) -> "Project":
        return Project.from_dict(self.to_dict())

    def enabled_step_count(self) -> int:
        return sum(1 for s in iter_steps(self.steps) if s.enabled)

    def total_step_count(self) -> int:
        return sum(1 for _ in iter_steps(self.steps))


def _to_float(value: Any, fallback: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _to_int(value: Any, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


@dataclass
class WorkspaceSettings:
    global_start_hotkey: str = "F9"
    global_stop_hotkey: str = "F10"
    scan_interval: float = 0.1
    record_mouse_move: bool = False
    update_source: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "global_start_hotkey": self.global_start_hotkey,
            "global_stop_hotkey": self.global_stop_hotkey,
            "scan_interval": float(self.scan_interval),
            "record_mouse_move": bool(self.record_mouse_move),
            "update_source": self.update_source,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "WorkspaceSettings":
        data = data or {}
        return cls(
            global_start_hotkey=str(data.get("global_start_hotkey") or "F9"),
            global_stop_hotkey=str(data.get("global_stop_hotkey") or "F10"),
            scan_interval=max(0.02, _to_float(data.get("scan_interval"), 0.1)),
            record_mouse_move=bool(data.get("record_mouse_move", False)),
            update_source=str(data.get("update_source") or "").strip(),
        )


# --------------------------------------------------------------------------
# Tree helpers
# --------------------------------------------------------------------------
def iter_steps(steps: list[Step], depth: int = 0) -> Iterator[tuple[Step, int]]:
    for step in steps:
        yield step, depth
        if step.children:
            yield from iter_steps(step.children, depth + 1)


def iter_tree(steps: list[Step]) -> Iterator[tuple[Step, list[Step], int, int]]:
    """Yield (step, siblings, index, depth)."""
    def walk(items: list[Step], depth: int):
        for index, step in enumerate(items):
            yield step, items, index, depth
            if step.children:
                yield from walk(step.children, depth + 1)
    yield from walk(steps, 0)


def find_step(steps: list[Step], step_id: str) -> tuple[Step, list[Step], int, int] | None:
    for step, siblings, index, depth in iter_tree(steps):
        if step.id == step_id:
            return step, siblings, index, depth
    return None


def remove_step(steps: list[Step], step_id: str) -> Step | None:
    found = find_step(steps, step_id)
    if not found:
        return None
    step, siblings, index, _ = found
    siblings.pop(index)
    return step


def insert_after(steps: list[Step], target_id: str | None, new_step: Step) -> None:
    if target_id:
        found = find_step(steps, target_id)
        if found:
            _, siblings, index, _ = found
            siblings.insert(index + 1, new_step)
            return
    steps.append(new_step)


def insert_before(steps: list[Step], target_id: str, new_step: Step) -> None:
    found = find_step(steps, target_id)
    if found:
        _, siblings, index, _ = found
        siblings.insert(index, new_step)
    else:
        steps.append(new_step)


def insert_into_block(steps: list[Step], block_id: str, new_step: Step) -> bool:
    found = find_step(steps, block_id)
    if not found:
        return False
    block = found[0]
    if block.type not in BLOCK_TYPES:
        return False
    block.children.append(new_step)
    return True


def parent_block_of(steps: list[Step], step_id: str) -> Step | None:
    """Return the nearest image/OCR block that encloses this step, if any."""
    result: Step | None = None

    def walk(items: list[Step], enclosing: Step | None):
        nonlocal result
        for step in items:
            if step.id == step_id:
                result = enclosing
                return True
            next_enclosing = step if step.type in BOUND_BLOCKS else enclosing
            if step.children and walk(step.children, next_enclosing):
                return True
        return False

    walk(steps, None)
    return result


def image_scope_for_new_child(steps: list[Step], selected_id: str | None) -> Step | None:
    """If the selected step is a bound block or inside one, return that block."""
    if not selected_id:
        return None
    found = find_step(steps, selected_id)
    if not found:
        return None
    step = found[0]
    if step.type in BOUND_BLOCKS:
        return step
    return parent_block_of(steps, selected_id)


def count_steps(steps: list[Step]) -> int:
    return sum(1 for _ in iter_steps(steps))


# --------------------------------------------------------------------------
# Human-readable summaries used by step cards
# --------------------------------------------------------------------------
_BUTTON_LABELS = {"left": "左键", "right": "右键", "middle": "中键"}
_ON_MISS_LABELS = {"continue": "继续下一步", "stop": "结束项目"}


def target_summary(target: dict[str, Any] | None) -> str:
    if not target:
        return "当前位置"
    kind = target.get("kind")
    if kind in ("bound", "text_bound"):
        base = "识别到的图像" if kind == "bound" else "识别到的文字"
        dx, dy = int(target.get("dx", 0)), int(target.get("dy", 0))
        if dx == 0 and dy == 0:
            return base
        return f"{base} ({dx:+d}, {dy:+d})"
    return f"({int(target.get('x', 0))}, {int(target.get('y', 0))})"


def step_title(step: Step) -> str:
    p = step.params
    t = step.type
    if t == "click":
        prefix = "双击" if int(p.get("clicks", 1)) >= 2 else "点击"
        return f"{prefix}{_BUTTON_LABELS.get(p.get('button', 'left'), '左键')}"
    if t == "move":
        return "移动鼠标"
    if t == "drag":
        return "拖拽"
    if t == "scroll":
        return "滚动滚轮"
    if t == "mouse_down":
        return f"按住{_BUTTON_LABELS.get(p.get('button', 'left'), '左键')}"
    if t == "mouse_up":
        return f"松开{_BUTTON_LABELS.get(p.get('button', 'left'), '左键')}"
    if t == "key":
        return f"按键 {keymap.label(str(p.get('key', '')))}"
    if t == "hotkey":
        return f"组合键 {keymap.keys_label(list(p.get('keys') or []))}"
    if t == "text":
        return "输入文本"
    if t == "key_down":
        return f"按住 {keymap.label(str(p.get('key', '')))}"
    if t == "key_up":
        return f"松开 {keymap.label(str(p.get('key', '')))}"
    if t == "wait":
        return "等待"
    if t == "random_wait":
        return "随机等待"
    if t == "image":
        return "图像条件"
    if t == "ocr":
        return "文字识别"
    if t == "repeat":
        return "重复块"
    return TYPE_TITLES.get(t, t)


def step_detail(step: Step) -> str:
    p = step.params
    t = step.type
    if t == "click":
        return target_summary(p.get("target"))
    if t == "move":
        return target_summary(p.get("target"))
    if t == "drag":
        return f"{target_summary(p.get('start'))} → {target_summary(p.get('end'))} · {float(p.get('duration', 0.5)):g} 秒"
    if t == "scroll":
        amount = int(p.get("amount", 0))
        direction = "向上" if amount > 0 else ("向下" if amount < 0 else "不滚动")
        loc = target_summary(p.get("target")) if p.get("target") else "当前位置"
        return f"{direction} {abs(amount)} 格 · {loc}"
    if t == "mouse_down":
        extra = target_summary(p.get("target")) if p.get("target") else "当前位置"
        return extra
    if t == "mouse_up":
        return "松开并结束按住"
    if t == "text":
        text = str(p.get("text", "")).replace("\n", " ↵ ")
        if len(text) > 18:
            text = text[:18] + "…"
        return f"“{text}”" if text else "尚未填写文本"
    if t == "wait":
        return f"{float(p.get('seconds', 0)):g} 秒"
    if t == "random_wait":
        return f"{float(p.get('min', 0)):g} – {float(p.get('max', 0)):g} 秒"
    if t == "image":
        count = len(p.get("templates") or [])
        names = "未选图片" if count == 0 else (f"{count} 张图片" if count == 1 else f"{count} 张图片（任一命中）")
        region = "全屏" if not p.get("region") else "指定范围"
        timeout = float(p.get("timeout", 0))
        wait = "立即判断" if timeout <= 0 else f"最多等 {timeout:g} 秒"
        if int(p.get("multi", 0)):
            wait += " · 对每个命中执行"
        miss = _ON_MISS_LABELS.get(p.get("on_miss", "continue"), "继续下一步")
        line2 = f"{wait} · 找不到{miss}"
        if int(p.get("multi", 0)):
            line2 += " · 每个命中都执行"
        return f"{names} · {region} · 阈值 {float(p.get('threshold', 0.9)):.2f}\n{line2}"
    if t == "ocr":
        raw = str(p.get("text", "")).strip().replace("\n", " ")
        shown = raw[:14] + "…" if len(raw) > 14 else raw
        head = f"“{shown}”" if shown else "尚未填写文字"
        mode = "整行一致" if p.get("match") == "exact" else "包含"
        if not p.get("ignore_case", True):
            mode += "·区分大小写"
        region = "全屏" if not p.get("region") else "指定范围"
        timeout = float(p.get("timeout", 0))
        wait = "立即判断" if timeout <= 0 else f"最多等 {timeout:g} 秒"
        miss = _ON_MISS_LABELS.get(p.get("on_miss", "continue"), "继续下一步")
        line2 = f"{wait} · 找不到{miss}"
        if int(p.get("multi", 0)):
            line2 += " · 每个匹配都执行"
        return f"查找 {head} · {mode} · {region}\n{line2}"
    if t == "repeat":
        interval = float(p.get("interval", 0))
        extra = f" · 间隔 {interval:g} 秒" if interval > 0 else ""
        return f"重复 {int(p.get('count', 1))} 次{extra}"
    return ""


def describe_step(step: Step) -> str:
    return f"{step_title(step)} · {step_detail(step)}" if step_detail(step) else step_title(step)
