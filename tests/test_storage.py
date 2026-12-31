import json
import zipfile
from pathlib import Path

import pytest

from keyflow.model import Project, WorkspaceSettings, make_step, point
from keyflow.storage import WorkspaceStore


def _project_with_image(store, ws, name="演示项目"):
    project = store.create_project(ws, name)
    rel = store.next_asset_rel(project.id, ".png")
    path = store.resolve_asset(project.id, rel)
    path.write_bytes(b"\x89PNG\r\n\x1a\nfake-image")
    project.steps = [make_step("image", {"templates": [rel]}, children=[make_step("click", {"target": point(10, 20)})])]
    store.save_project(project)
    return project, rel


def test_create_save_load_roundtrip(store, workspace):
    project = store.create_project(workspace, "项目一")
    project.loop_mode = "count"
    project.loop_count = 3
    project.steps = [make_step("wait", {"seconds": 0.25}), make_step("hotkey", {"keys": ["ctrl", "c"]})]
    store.save_project(project)
    workspace.selected_id = project.id
    store.save_workspace(workspace)

    loaded = store.load_workspace()
    assert [p.name for p in loaded.projects] == ["项目一"]
    p = loaded.selected()
    assert p is not None and p.id == project.id
    assert p.loop_mode == "count" and p.loop_count == 3
    assert [s.type for s in p.steps] == ["wait", "hotkey"]
    assert p.steps[1].params["keys"] == ["ctrl", "c"]


def test_unique_names(store, workspace):
    a = store.create_project(workspace, "同名")
    b = store.create_project(workspace, "同名")
    assert a.name == "同名"
    assert b.name == "同名 2"
    store.delete_project(workspace, a.id)
    assert store.unique_name("同名", workspace) == "同名"


def test_project_backup_recovery(store, workspace):
    project, _ = _project_with_image(store, workspace, "原始")
    project.name = "更新后"
    project.steps.append(make_step("wait", {"seconds": 0.1}))
    store.save_project(project)  # creates project.json.bak with "原始"
    path = store.project_dir(project.id) / "project.json"
    path.write_text("{ broken json", encoding="utf-8")

    loaded = store.load_workspace()
    recovered = loaded.find(project.id)
    assert recovered is not None
    assert recovered.name == "原始"
    assert any("已损坏" in w for w in loaded.warnings)
    assert list(store.project_dir(project.id).glob("project.json.corrupt-*"))


def test_workspace_corruption_is_quarantined(store, workspace):
    project = store.create_project(workspace, "保留我")
    store.workspace_file.write_text("not json", encoding="utf-8")
    loaded = store.load_workspace()
    assert loaded.find(project.id) is not None
    assert any("workspace.json" in w for w in loaded.warnings)


def test_duplicate_copies_assets_and_ids(store, workspace):
    project, rel = _project_with_image(store, workspace)
    clone = store.duplicate_project(workspace, project.id)
    assert clone is not None
    assert clone.id != project.id
    assert clone.name == "演示项目 副本"
    assert clone.steps[0].params["templates"] == [rel]
    assert not (set(s.id for s in project.steps) & set(s.id for s in clone.steps))
    assert store.resolve_asset(clone.id, rel).exists()
    assert clone in workspace.projects and workspace.selected_id == clone.id


def test_delete_moves_folder_to_trash(store, workspace):
    project, _ = _project_with_image(store, workspace)
    folder = store.project_dir(project.id)
    store.delete_project(workspace, project.id)
    assert not folder.exists()
    assert workspace.projects == [] and workspace.selected_id is None
    trash = list(store.trash_dir.iterdir())
    assert len(trash) == 1
    assert (trash[0] / "project.json").exists()


def test_export_import_roundtrip_only_referenced_assets(store, workspace, tmp_path):
    project, rel = _project_with_image(store, workspace, "导出项目")
    orphan = store.assets_dir(project.id) / "orphan.png"
    orphan.write_bytes(b"orphan")
    archive = tmp_path / "out.kfproj"
    store.export_project(project, archive)
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
    assert "project.json" in names
    assert rel in names
    assert "assets/orphan.png" not in names

    imported = store.import_project(workspace, archive)
    assert imported.id != project.id
    assert imported.name == "导出项目 2"
    assert store.resolve_asset(imported.id, rel).exists()
    assert len(workspace.projects) == 2


def test_import_rejects_unsafe_or_incomplete_archives(store, workspace, tmp_path):
    # Missing image
    bad = tmp_path / "bad.kfproj"
    project = store.create_project(workspace, "坏项目")
    project.steps = [make_step("image", {"templates": ["assets/missing.png"]})]
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("project.json", json.dumps(project.to_dict()))
    with pytest.raises(ValueError):
        store.import_project(workspace, bad)

    # Path traversal
    bad2 = tmp_path / "bad2.kfproj"
    with zipfile.ZipFile(bad2, "w") as zf:
        zf.writestr("project.json", json.dumps(project.to_dict()))
        zf.writestr("../evil.txt", "x")
    with pytest.raises(ValueError):
        store.import_project(workspace, bad2)
    assert len(workspace.projects) == 1


def test_tray_default_is_off_and_old_projects_are_migrated():
    from keyflow.model import Project, SCHEMA_VERSION
    assert SCHEMA_VERSION == 2
    assert Project().hide_to_tray is False
    old = {
        "schema_version": 1, "name": "旧项目", "hide_to_tray": True,
        "loop_mode": "forever", "steps": [],
    }
    migrated = Project.from_dict(old)
    assert migrated.hide_to_tray is False
    assert migrated.schema_version == SCHEMA_VERSION
    new_dict = Project(hide_to_tray=True).to_dict()
    assert new_dict["schema_version"] == SCHEMA_VERSION
    assert Project.from_dict(new_dict).hide_to_tray is True


def test_reorder_and_settings(store, workspace):
    a = store.create_project(workspace, "A")
    b = store.create_project(workspace, "B")
    c = store.create_project(workspace, "C")
    store.reorder(workspace, [c.id, a.id, b.id])
    assert [p.id for p in workspace.projects] == [c.id, a.id, b.id]
    workspace.settings = WorkspaceSettings(global_start_hotkey="F1", record_mouse_move=True)
    store.save_workspace(workspace)
    loaded = store.load_workspace()
    assert loaded.settings.global_start_hotkey == "F1"
    assert loaded.settings.record_mouse_move is True
