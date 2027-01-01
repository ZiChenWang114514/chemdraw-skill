"""Images are read and written at a path whose characters the system's code page may not hold."""

import pytest

pytest.importorskip("cv2")

import numpy as np

from cdxml_toolkit.image import cv_io

FOLDER = "\u5ba1\u67e5-\u03c0"  # Chinese characters and a Greek letter in one folder name


def _picture():
    picture = np.full((8, 10, 3), 255, dtype=np.uint8)
    picture[2:5, 3:7] = (0, 0, 0)
    return picture


def test_a_picture_survives_a_path_outside_the_code_page(tmp_path):
    target = tmp_path / FOLDER / "\u5206\u6bb5-1.png"

    cv_io.write_image(str(target), _picture())

    assert target.is_file() and target.stat().st_size > 0
    read_back = cv_io.read_image(str(target))
    assert read_back is not None
    assert read_back.shape == (8, 10, 3)
    assert np.array_equal(read_back, _picture())


def test_a_missing_or_unreadable_file_reads_as_nothing(tmp_path):
    assert cv_io.read_image(str(tmp_path / FOLDER / "none.png")) is None
    empty = tmp_path / "empty.png"
    empty.write_bytes(b"")
    assert cv_io.read_image(str(empty)) is None
    text = tmp_path / "notes.png"
    text.write_text("this is no picture", encoding="utf-8")
    assert cv_io.read_image(str(text)) is None


def test_a_write_that_cannot_happen_says_so(tmp_path):
    with pytest.raises(ValueError):
        cv_io.write_image(str(tmp_path / "crop.png"), np.zeros((0, 0, 3), dtype=np.uint8))

