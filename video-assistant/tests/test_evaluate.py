"""Tests de l'outil d'évaluation (précision, rappel, F1)."""

import pytest

from app.evaluate import merge, read_annotations, score


def test_perfect_selection():
    assert score([(10, 20)], [(10, 20)]) == (1.0, 1.0, 1.0)


def test_partial_overlap():
    precision, recall, f1 = score([(0, 10)], [(5, 25)])

    assert precision == pytest.approx(0.5)     # 5 s utiles sur 10 s retenues
    assert recall == pytest.approx(0.25)       # 5 s sur 20 s annotées
    assert f1 == pytest.approx(2 * 0.5 * 0.25 / 0.75)


def test_no_overlap():
    assert score([(0, 5)], [(10, 20)]) == (0.0, 0.0, 0.0)


def test_merge_overlapping_intervals():
    assert merge([(5, 8), (0, 6), (10, 12)]) == [(0, 8), (10, 12)]


def test_read_annotations(tmp_path):
    path = tmp_path / "annotations.csv"
    path.write_text("start,end\n12.5,18\n3,4\n", encoding="utf-8")

    assert read_annotations(path) == [(3.0, 4.0), (12.5, 18.0)]


def test_read_annotations_rejects_invalid_interval(tmp_path):
    path = tmp_path / "annotations.csv"
    path.write_text("start,end\n10,5\n", encoding="utf-8")

    with pytest.raises(ValueError):
        read_annotations(path)
