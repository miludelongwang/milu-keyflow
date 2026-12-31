import numpy as np

from keyflow.model import (
    Project, WorkspaceSettings, bound, make_step, point, text_bound,
)
from keyflow.validation import issues_by_step, first_step_issue, validate_project


def _write_image(path, w=20, h=12):
    path.parent.mkdir(parents=True, exist_ok=True)
    img = np.zeros((h, w, 3), dtype=np.uint8)
    img[:, :] = (30, 120, 200)
    import cv2
    ok, buf = cv2.imencode(".png", img)
    assert ok
    path.write_bytes(buf.tobytes())


def _image_project(tmp_path, **params):
    _write_image(tmp_path / "assets" / "a.png", 20, 12)
    base = {"templates": ["assets/a.png"], "region": None, "threshold": 0.9,
            "timeout": 1.0, "on_miss": "continue", "multi": False}
    base.update(params)
    return Project(steps=[make_step("image", base, children=[make_step("click", {"target": bound(0, 0)})])])


def test_empty_project_and_all_disabled():
    p = Project()
    issues = validate_project(p, "/tmp")
    assert any("还没有步骤" in i.message for i in issues)

    step = make_step("wait", {"seconds": 1})
    step.enabled = False
    p.steps = [step]
    issues = validate_project(p, "/tmp")
    assert any("所有步骤都已停用" in i.message for i in issues)


def test_valid_project_with_image_miss_and_bound(tmp_path):
    p = _image_project(tmp_path)
    assert validate_project(p, tmp_path) == []


def test_image_without_templates_and_missing_file(tmp_path):
    p = Project(steps=[make_step("image", {"templates": []})])
    assert any("还没有识别图片" in i.message for i in validate_project(p, tmp_path))
    p = Project(steps=[make_step("image", {"templates": ["assets/nope.png"]})])
    assert any("图片文件不存在" in i.message for i in validate_project(p, tmp_path))


def test_region_smaller_than_template_and_bad_threshold(tmp_path):
    p = _image_project(tmp_path, region=[0, 0, 10, 10], threshold=0.3)
    messages = [i.message for i in validate_project(p, tmp_path)]
    assert any("范围不能小于模板" in m for m in messages)
    assert any("阈值" in m for m in messages)


def test_bound_target_outside_image_is_invalid(tmp_path):
    p = Project(steps=[make_step("click", {"target": bound(5, 5)})])
    assert any("只能放在图像条件块内" in i.message for i in validate_project(p, tmp_path))
    p = _image_project(tmp_path)
    p.steps[0].children[0].params["target"] = bound(5, 5)
    assert validate_project(p, tmp_path) == []


def test_points_out_of_screen(tmp_path):
    p = Project(steps=[make_step("click", {"target": point(5000, 10)})])
    issues = validate_project(p, tmp_path, screen_bounds=(0, 0, 1920, 1080))
    assert any("超出屏幕范围" in i.message for i in issues)
    p.steps[0].params["target"] = point(100, 100)
    assert validate_project(p, tmp_path, screen_bounds=(0, 0, 1920, 1080)) == []


def test_bad_numbers_and_random_wait(tmp_path):
    p = Project(steps=[
        make_step("wait", {"seconds": -1}),
        make_step("random_wait", {"min": 2, "max": 1}),
        make_step("repeat", {"count": 0, "interval": -1}),
        make_step("scroll", {"amount": 0}),
        make_step("drag", {"duration": 0}),
        make_step("text", {"text": ""}),
        make_step("hotkey", {"keys": []}),
    ])
    messages = [i.message for i in validate_project(p, tmp_path)]
    assert any("等待时间" in m for m in messages)
    assert any("最短等待时间" in m for m in messages)
    assert any("重复次数" in m for m in messages)
    assert any("滚动格数" in m for m in messages)
    assert any("拖拽持续时间" in m for m in messages)
    assert any("请输入要输入的文本" in m for m in messages)
    assert any("还没有设置组合键" in m for m in messages)


def test_nesting_depth_limit(tmp_path):
    def nested(depth):
        step = make_step("wait", {"seconds": 0.1})
        for _ in range(depth):
            step = make_step("repeat", {"count": 1}, children=[step])
        return step
    p = Project(steps=[nested(4)])
    assert validate_project(p, tmp_path) == []
    p = Project(steps=[nested(5)])
    assert any("嵌套最多 4 层" in i.message for i in validate_project(p, tmp_path))


def test_disabled_steps_are_not_validated(tmp_path):
    bad = make_step("text", {"text": ""})
    bad.enabled = False
    p = Project(steps=[bad, make_step("wait", {"seconds": 0.1})])
    assert validate_project(p, tmp_path) == []


def test_hotkey_conflicts(tmp_path):
    settings = WorkspaceSettings(global_start_hotkey="F9", global_stop_hotkey="F10")
    p = Project(
        loop_mode="forever",
        start_hotkey="F9",
        steps=[make_step("wait", {"seconds": 1})],
    )
    issues = validate_project(p, tmp_path, settings=settings)
    assert any("与全局热键冲突" in i.message for i in issues)

    p.start_hotkey = "F8"
    assert any("F8" in i.message for i in validate_project(p, tmp_path, settings=settings))

    p.start_hotkey = "F1"
    other = {("f1",): "其他项目"}
    assert any("其他项目" in i.message for i in validate_project(p, tmp_path, settings, other))
    p.start_hotkey = ""
    assert validate_project(p, tmp_path, settings, other) == []


def test_ocr_block_and_text_bound_validation(tmp_path):
    good = make_step("ocr", {"text": "确认签到"}, children=[
        make_step("click", {"target": text_bound(0, 0)}),
    ])
    assert validate_project(Project(steps=[good]), tmp_path) == []

    empty = Project(steps=[make_step("ocr")])
    issues = validate_project(empty, tmp_path)
    assert any("请输入要查找的文字" in i.message for i in issues)

    bad = make_step("ocr", {"text": "x", "match": "fuzzy", "timeout": -1,
                            "region": [0, 0, 0, 10], "on_miss": "x", "multi": "yes"})
    messages = [i.message for i in validate_project(Project(steps=[bad]), tmp_path)]
    assert any("匹配方式无效" in m for m in messages)
    assert any("最长等待时间" in m for m in messages)
    assert any("识别范围必须大于 0" in m for m in messages)
    assert any("找不到文字时的处理方式无效" in m for m in messages)
    assert any("全部匹配的设置无效" in m for m in messages)

    outside = Project(steps=[make_step("click", {"target": text_bound(0, 0)})])
    assert any("识别到的文字" in i.message and "只能放在文字识别块内" in i.message
               for i in validate_project(outside, tmp_path))

    wrong_image_target = make_step("ocr", {"text": "x"}, children=[
        make_step("click", {"target": bound(0, 0)}),
    ])
    messages = [i.message for i in validate_project(Project(steps=[wrong_image_target]), tmp_path)]
    assert any("识别到的图像" in m for m in messages)

    wrong_text_target = _image_project(tmp_path)
    wrong_text_target.steps[0].children[0].params["target"] = text_bound(0, 0)
    messages = [i.message for i in validate_project(wrong_text_target, tmp_path)]
    assert any("识别到的文字" in m for m in messages)


def test_ocr_nesting_depth(tmp_path):
    step = make_step("ocr", {"text": "x"})
    for _ in range(3):
        step = make_step("repeat", {"count": 1}, children=[step])
    assert validate_project(Project(steps=[step]), tmp_path) == []
    extra = make_step("ocr", {"text": "x"}, children=[step])
    assert any("嵌套最多 4 层" in i.message for i in validate_project(Project(steps=[extra]), tmp_path))


def test_issues_map_and_first_step(tmp_path):
    s1 = make_step("text", {"text": ""})
    s2 = make_step("wait", {"seconds": -1})
    p = Project(steps=[s1, s2])
    issues = validate_project(p, tmp_path)
    mapping = issues_by_step(issues)
    assert s1.id in mapping and s2.id in mapping
    assert first_step_issue(issues).step_id == s1.id
