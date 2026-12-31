from pathlib import Path

import numpy as np
import pytest

from keyflow.engine.ocr import (
    OcrLine, OcrWord, WindowsOcr, find_text_matches,
)
from keyflow.engine.vision import load_image_unicode


def word(text, left, top, width, height):
    return OcrWord(text, left, top, width, height)


def test_contains_ignores_spaces_and_merges_word_boxes():
    line = OcrLine("确 认 签 到", [
        word("确", 30, 60, 20, 20), word("认", 52, 60, 20, 20),
        word("签", 74, 60, 20, 20), word("到", 96, 60, 20, 20),
    ])
    hits = find_text_matches([line], "确认签到", "contains", True)
    assert len(hits) == 1
    hit = hits[0]
    assert hit.left == 30 and hit.top == 60
    assert hit.width == 86 and hit.height == 20
    assert hit.cx == 73 and hit.cy == 70


def test_contains_partial_and_exact_differ():
    line = OcrLine("确认签到 开始游戏", [
        word("确认签到", 0, 0, 100, 20), word("开始游戏", 110, 0, 100, 20),
    ])
    partial = find_text_matches([line], "签到", "contains", True)
    assert len(partial) == 1
    exact = find_text_matches([line], "确认签到", "exact", True)
    assert exact == []
    exact_line = find_text_matches([line], "确认签到 开始游戏", "exact", True)
    assert len(exact_line) == 1
    assert exact_line[0].left == 0 and exact_line[0].width == 210


def test_case_sensitivity_and_multiple_occurrences():
    line = OcrLine("OK ok", [
        word("OK", 10, 20, 20, 10), word("ok", 50, 20, 20, 10),
    ])
    insensitive = find_text_matches([line], "ok", "contains", True)
    assert [round(h.cx) for h in insensitive] == [20, 60]
    sensitive = find_text_matches([line], "ok", "contains", False)
    assert [round(h.cx) for h in sensitive] == [60]


def test_matches_spanning_words_and_reading_order():
    line1 = OcrLine("A B", [word("A", 100, 40, 10, 10), word("B", 120, 40, 10, 10)])
    line2 = OcrLine("A B", [word("A", 5, 10, 10, 10), word("B", 20, 10, 10, 10)])
    hits = find_text_matches([line1, line2], "AB", "contains", True)
    assert len(hits) == 2
    # Sorted top-to-bottom: line2's AB (x 5..30, width 25) comes first.
    assert hits[0].left == 5 and hits[0].width == 25
    assert hits[1].left == 100 and hits[1].width == 30


def test_empty_target_or_lines():
    line = OcrLine("abc", [word("abc", 0, 0, 30, 10)])
    assert find_text_matches([line], "   ", "contains", True) == []
    assert find_text_matches([], "abc", "contains", True) == []


def _fixture_path():
    return Path(__file__).resolve().parent / "fixtures" / "ocr_sample.png"


def _has_chinese_ocr() -> bool:
    return any(str(tag).lower().startswith("zh") for tag in WindowsOcr.available_languages())


@pytest.mark.skipif(not _has_chinese_ocr(), reason="Chinese Windows OCR language pack not installed")
def test_real_windows_ocr_and_region_mapping():
    image = load_image_unicode(_fixture_path())
    assert image is not None
    ocr = WindowsOcr()
    result = ocr.recognize(image)
    assert result.lines
    hits = find_text_matches(result.lines, "确认签到", "contains", True)
    assert len(hits) == 1
    assert 80 <= hits[0].cx <= 140
    assert 65 <= hits[0].cy <= 105
    assert len(find_text_matches(result.lines, "ok", "contains", True)) == 1

    # A secondary-monitor frame with a non-zero virtual-desktop origin. Paste
    # the fixture at local (100, 50) = global (2100, 150), then let OCR crop
    # that region and upscale the small crop. Boxes must come back to global
    # virtual-desktop coordinates.
    frame = np.full((300, 900, 3), 240, dtype=np.uint8)
    frame[50:50 + image.shape[0], 100:100 + image.shape[1]] = image
    ocr2 = WindowsOcr()
    result2 = ocr2.recognize(
        frame, region=[2100, 150, 720, 180], origin=(2000, 100),
    )
    hits2 = find_text_matches(result2.lines, "开始游戏", "contains", True)
    assert len(hits2) == 1
    assert 2340 <= hits2[0].cx <= 2420
    assert 215 <= hits2[0].cy <= 255
    assert result2.scale == 2.0


@pytest.mark.skipif(not _has_chinese_ocr(), reason="Chinese Windows OCR language pack not installed")
def test_ocr_outside_region_returns_nothing():
    image = load_image_unicode(_fixture_path())
    assert image is not None
    frame = np.full((400, 900, 3), 240, dtype=np.uint8)
    frame[200:380, 700:900] = image[:, :200]
    ocr = WindowsOcr()
    result = ocr.recognize(frame, region=[0, 0, 300, 150])
    hits = find_text_matches(result.lines, "确认签到", "contains", True)
    assert hits == []
