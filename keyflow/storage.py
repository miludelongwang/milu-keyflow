"""Workspace persistence: one folder per project, atomic JSON, backups, export."""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import tempfile
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .model import (
    Project, Step, WorkspaceSettings, iter_steps, new_id,
)


def _safe_filename(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name or "未命名脚本"


@dataclass
class Workspace:
    projects: list[Project] = field(default_factory=list)
    settings: WorkspaceSettings = field(default_factory=WorkspaceSettings)
    selected_id: str | None = None
    warnings: list[str] = field(default_factory=list)

    def find(self, project_id: str | None) -> Project | None:
        for project in self.projects:
            if project.id == project_id:
                return project
        return None

    def selected(self) -> Project | None:
        return self.find(self.selected_id)

    def names(self) -> list[str]:
        return [p.name for p in self.projects]


class WorkspaceStore:
    def __init__(self, data_dir: Path | str):
        self.root = Path(data_dir)
        self.projects_dir = self.root / "projects"
        self.trash_dir = self.root / "trash"
        self.workspace_file = self.root / "workspace.json"

    # ------------------------------------------------------------------ I/O
    def ensure_dirs(self) -> None:
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self.trash_dir.mkdir(parents=True, exist_ok=True)
        # Remove leftovers of interrupted imports (never project folders).
        for stale in self.projects_dir.glob(".import-*"):
            if stale.is_dir():
                shutil.rmtree(stale, ignore_errors=True)

    @staticmethod
    def _read_json(path: Path) -> Any:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _quarantine(self, path: Path) -> Path | None:
        if not path.exists():
            return None
        stamp = time.strftime("%Y%m%d_%H%M%S")
        target = path.with_name(f"{path.name}.corrupt-{stamp}")
        try:
            path.replace(target)
            return target
        except OSError:
            return None

    def _atomic_write_json(self, path: Path, data: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        backup = path.with_suffix(path.suffix + ".bak")
        if path.exists():
            try:
                shutil.copy2(path, backup)
            except OSError:
                pass
        tmp = path.with_suffix(path.suffix + f".tmp-{os.getpid()}")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)

    def _read_with_recovery(self, path: Path, warnings: list[str]) -> Any | None:
        if not path.exists():
            return None
        try:
            return self._read_json(path)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            moved = self._quarantine(path)
            warnings.append(f"{path.name} 已损坏（{exc}），已隔离" + (f"到 {moved.name}" if moved else ""))
        backup = path.with_suffix(path.suffix + ".bak")
        if backup.exists():
            try:
                data = self._read_json(backup)
                warnings.append(f"已从 {backup.name} 恢复 {path.name}")
                return data
            except (OSError, ValueError, json.JSONDecodeError):
                self._quarantine(backup)
                warnings.append(f"{backup.name} 也已损坏，无法恢复")
        return None

    # ------------------------------------------------------------- workspace
    def project_dir(self, project_id: str) -> Path:
        return self.projects_dir / project_id

    def assets_dir(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "assets"

    def ensure_project_dirs(self, project_id: str) -> Path:
        assets = self.assets_dir(project_id)
        assets.mkdir(parents=True, exist_ok=True)
        return assets

    def load_project_file(self, project_id: str, warnings: list[str]) -> Project | None:
        folder = self.project_dir(project_id)
        path = folder / "project.json"
        data = self._read_with_recovery(path, warnings)
        if data is None:
            return None
        try:
            project = Project.from_dict(data)
        except (ValueError, TypeError, KeyError) as exc:
            warnings.append(f"项目 {project_id[:8]} 无法读取：{exc}")
            return None
        project.id = project_id
        return project

    def load_workspace(self) -> Workspace:
        self.ensure_dirs()
        warnings: list[str] = []
        index = self._read_with_recovery(self.workspace_file, warnings)
        if not isinstance(index, dict):
            index = {}
        settings = WorkspaceSettings.from_dict(index.get("settings"))
        order = [str(x) for x in (index.get("order") or [])]
        selected = index.get("selected")
        ws = Workspace(settings=settings, warnings=warnings)

        loaded: dict[str, Project] = {}
        for pid in order:
            if not (self.project_dir(pid) / "project.json").exists():
                warnings.append(f"找不到项目文件夹：{pid}")
                continue
            project = self.load_project_file(pid, warnings)
            if project:
                loaded[pid] = project
        folders = sorted(
            [p.name for p in self.projects_dir.iterdir()
             if p.is_dir() and not p.name.startswith(".")],
            key=lambda n: (self.project_dir(n) / "project.json").stat().st_mtime
            if (self.project_dir(n) / "project.json").exists() else 0,
        )
        for pid in folders:
            if pid in loaded or pid not in {f.name for f in self.projects_dir.iterdir() if f.is_dir()}:
                continue
            if pid in order:
                continue  # already reported missing/corrupt
            project = self.load_project_file(pid, warnings)
            if project:
                loaded[pid] = project
        ws.projects = [loaded[pid] for pid in order if pid in loaded]
        known = {p.id for p in ws.projects}
        for pid in folders:
            if pid in loaded and pid not in known:
                ws.projects.append(loaded[pid])
                known.add(pid)
        ws.selected_id = selected if selected in known else (ws.projects[0].id if ws.projects else None)
        return ws

    def save_workspace(self, ws: Workspace) -> None:
        self.ensure_dirs()
        data = {
            "version": 1,
            "order": [p.id for p in ws.projects],
            "selected": ws.selected_id,
            "settings": ws.settings.to_dict(),
        }
        if not self.workspace_file.exists():
            with open(self.workspace_file, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        else:
            self._atomic_write_json(self.workspace_file, data)

    def save_project(self, project: Project) -> None:
        self.ensure_project_dirs(project.id)
        project.updated_at = time.time()
        self._atomic_write_json(self.project_dir(project.id) / "project.json", project.to_dict())

    # -------------------------------------------------------------- projects
    def unique_name(self, name: str, ws: Workspace, exclude_id: str | None = None) -> str:
        base = (name or "").strip() or "未命名脚本"
        existing = {p.name for p in ws.projects if p.id != exclude_id}
        if base not in existing:
            return base
        for i in range(2, 10000):
            candidate = f"{base} {i}"
            if candidate not in existing:
                return candidate
        return f"{base} {new_id()[:4]}"

    def create_project(self, ws: Workspace, name: str | None = None) -> Project:
        self.ensure_dirs()
        if name is None:
            name = self.unique_name("未命名脚本", ws)
        else:
            name = self.unique_name(name, ws)
        project = Project(name=name)
        self.ensure_project_dirs(project.id)
        self.save_project(project)
        ws.projects.append(project)
        ws.selected_id = project.id
        self.save_workspace(ws)
        return project

    def duplicate_project(self, ws: Workspace, project_id: str) -> Project | None:
        source = ws.find(project_id)
        if not source:
            return None
        clone = source.clone()
        clone.id = new_id()
        clone.name = self.unique_name(f"{source.name} 副本", ws)
        clone.created_at = clone.updated_at = time.time()
        for step in clone.steps:
            step.renew_ids()
        dest = self.project_dir(clone.id)
        src_dir = self.project_dir(source.id)
        try:
            dest.mkdir(parents=True, exist_ok=True)
            if (src_dir / "assets").is_dir():
                shutil.copytree(src_dir / "assets", dest / "assets", dirs_exist_ok=True)
            else:
                (dest / "assets").mkdir(exist_ok=True)
            self.save_project(clone)
        except OSError:
            shutil.rmtree(dest, ignore_errors=True)
            raise
        index = next((i for i, p in enumerate(ws.projects) if p.id == source.id), len(ws.projects) - 1)
        ws.projects.insert(index + 1, clone)
        ws.selected_id = clone.id
        self.save_workspace(ws)
        return clone

    def delete_project(self, ws: Workspace, project_id: str) -> None:
        project = ws.find(project_id)
        if not project:
            return
        folder = self.project_dir(project_id)
        if folder.exists():
            self.trash_dir.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            target = self.trash_dir / f"{_safe_filename(project.name)}_{project_id[:8]}_{stamp}"
            try:
                shutil.move(str(folder), str(target))
            except OSError:
                shutil.copytree(folder, target, dirs_exist_ok=True)
                shutil.rmtree(folder, ignore_errors=True)
        idx = ws.projects.index(project)
        ws.projects.pop(idx)
        if ws.selected_id == project_id:
            if ws.projects:
                ws.selected_id = ws.projects[min(idx, len(ws.projects) - 1)].id
            else:
                ws.selected_id = None
        self.save_workspace(ws)

    def reorder(self, ws: Workspace, project_ids_in_order: list[str]) -> None:
        by_id = {p.id: p for p in ws.projects}
        reordered = [by_id[pid] for pid in project_ids_in_order if pid in by_id]
        for p in ws.projects:
            if p not in reordered:
                reordered.append(p)
        ws.projects = reordered
        self.save_workspace(ws)

    # ------------------------------------------------------- export / import
    def export_project(self, project: Project, zip_path: Path) -> None:
        folder = self.project_dir(project.id)
        referenced: list[str] = []
        for step, _ in iter_steps(project.steps):
            if step.type != "image":
                continue
            for rel in step.params.get("templates") or []:
                if not isinstance(rel, str) or not rel or ".." in Path(rel).parts:
                    raise ValueError(f"图片路径无效：{rel!r}")
                if rel not in referenced:
                    referenced.append(rel)
        # Make sure the folder exists, then build a self-contained archive.
        folder.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("project.json", json.dumps(project.to_dict(), ensure_ascii=False, indent=2))
            for rel in referenced:
                path = (folder / rel).resolve()
                try:
                    path.relative_to(folder.resolve())
                except ValueError as exc:
                    raise ValueError(f"图片路径超出项目目录：{rel}") from exc
                if not path.is_file():
                    raise FileNotFoundError(f"找不到项目图片：{rel}")
                zf.write(path, Path(rel).as_posix())

    def import_project(self, ws: Workspace, zip_path: Path) -> Project:
        self.ensure_dirs()
        temp = self.projects_dir / f".import-{new_id()}"
        temp.mkdir(parents=True, exist_ok=False)
        try:
            with zipfile.ZipFile(zip_path, "r") as zf:
                names = zf.namelist()
                if "project.json" not in names:
                    raise ValueError("不是有效的迷路的keyflow 项目文件：缺少 project.json")
                data = json.loads(zf.read("project.json").decode("utf-8"))
                project = Project.from_dict(data)
                project.id = new_id()
                project.name = self.unique_name(project.name, ws)
                project.created_at = project.updated_at = time.time()
                # copy files with strict path validation
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    name = info.filename
                    if name == "project.json":
                        continue
                    if not name.startswith("assets/"):
                        raise ValueError(f"项目文件包含不允许的路径：{name}")
                    rel = Path(name)
                    if rel.is_absolute() or ".." in rel.parts:
                        raise ValueError(f"项目文件包含不安全路径：{name}")
                    target = (temp / rel).resolve()
                    try:
                        target.relative_to(temp.resolve())
                    except ValueError as exc:
                        raise ValueError(f"项目文件包含不安全路径：{name}") from exc
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with open(target, "wb") as f:
                        f.write(zf.read(info))
                # ensure every referenced image exists in the archive
                for step, _ in iter_steps(project.steps):
                    if step.type != "image":
                        continue
                    for rel in step.params.get("templates") or []:
                        if not isinstance(rel, str) or not (temp / rel).is_file():
                            raise ValueError(f"项目文件缺少图片：{rel}")
                (temp / "project.json").write_text(
                    json.dumps(project.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
                dest = self.project_dir(project.id)
                os.replace(temp, dest)
                temp = None  # type: ignore[assignment]
        finally:
            if temp is not None and temp.exists():
                shutil.rmtree(temp, ignore_errors=True)
        ws.projects.append(project)
        ws.selected_id = project.id
        self.save_workspace(ws)
        return project

    # --------------------------------------------------------------- assets
    def next_asset_rel(self, project_id: str, ext: str = ".png") -> str:
        assets = self.ensure_project_dirs(project_id)
        filename = f"{new_id()}{ext}"
        while (assets / filename).exists():
            filename = f"{new_id()}{ext}"
        return f"assets/{filename}"

    def resolve_asset(self, project_id: str, rel: str) -> Path:
        return self.project_dir(project_id) / rel

    def remove_unused_assets(self, project: Project) -> None:
        used: set[str] = set()
        for step, _ in iter_steps(project.steps):
            if step.type == "image":
                for rel in step.params.get("templates") or []:
                    if isinstance(rel, str):
                        used.add(rel)
        assets = self.assets_dir(project.id)
        if not assets.is_dir():
            return
        for path in assets.iterdir():
            if not path.is_file():
                continue
            rel = f"assets/{path.name}"
            if rel not in used:
                try:
                    path.unlink()
                except OSError:
                    pass
