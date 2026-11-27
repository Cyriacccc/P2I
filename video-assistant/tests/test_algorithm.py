"""Tests de l'algorithme de détection et de sélection du Best Of."""

import numpy as np
import pytest

from app.highlight_detection import detect_highlights, select_bestof_segments
from app.utils import merge_close_segments, normalize_signal
from app.video_analysis import build_scene_segments, detect_scene_cuts

FPS = 30


def total_frames(segments):
    return sum(end - start for start, end in segments)


def assert_sorted_without_overlap(segments):
    for (_, end), (next_start, _) in zip(segments, segments[1:], strict=False):
        assert end <= next_start


# --------------------------------------------------
# OUTILS
# --------------------------------------------------

def test_normalize_signal_scales_between_0_and_1():
    result = normalize_signal(np.array([2.0, 4.0, 6.0]))

    assert result.tolist() == [0.0, 0.5, 1.0]


def test_normalize_signal_handles_constant_and_empty_signals():
    constant = np.array([3.0, 3.0, 3.0])

    assert normalize_signal(constant).tolist() == [3.0, 3.0, 3.0]
    assert len(normalize_signal(np.array([]))) == 0


def test_merge_close_segments_merges_only_small_gaps():
    segments = [(50, 60), (0, 10), (12, 20)]

    merged = merge_close_segments(segments, max_gap_frames=5)

    assert merged == [(0, 20), (50, 60)]


def test_merge_close_segments_empty():
    assert merge_close_segments([], max_gap_frames=5) == []


# --------------------------------------------------
# COUPURES DE SCÈNE
# --------------------------------------------------

def test_detect_scene_cuts_finds_spikes_and_ignores_close_duplicates():
    motion = np.ones(300)
    motion[100] = 50   # vraie coupure
    motion[103] = 50   # trop proche de la précédente : ignorée
    motion[200] = 50   # vraie coupure

    _, _, _, cuts = detect_scene_cuts(motion, FPS, k_video_cut=2.0)

    assert cuts == [100, 200]


def test_build_scene_segments_limits_scene_duration():
    segments = build_scene_segments([0, 30, 300], FPS, max_scene_duration=3.0)

    # La 2e scène (270 frames) est raccourcie à 3 s = 90 frames
    assert segments == [(0, 30), (30, 120)]


# --------------------------------------------------
# MOMENTS FORTS
# --------------------------------------------------

def test_detect_highlights_finds_the_active_passages():
    signal = np.zeros(900)
    signal[300:360] = 1.0   # moment fort de 2 s
    signal[600:690] = 0.8   # moment fort de 3 s, moins intense

    moments, smoothed, threshold = detect_highlights(signal, FPS)

    assert len(moments) == 2
    assert len(smoothed) == len(signal)

    # Triés par score décroissant
    (first_start, first_end, first_score), (second_start, _, second_score) = moments

    assert first_score >= second_score
    assert 290 <= first_start <= 310 and 350 <= first_end <= 370
    assert 590 <= second_start <= 610


def test_detect_highlights_ignores_too_short_passages():
    signal = np.zeros(900)
    signal[300:305] = 1.0   # 5 frames, moins que 0,5 s

    moments, _, _ = detect_highlights(signal, FPS, min_duration_seconds=0.5)

    assert moments == []


# --------------------------------------------------
# SÉLECTION DU BEST OF
# --------------------------------------------------

def make_moments(count, length_seconds=4, spacing_seconds=20):
    """Moments forts réguliers, du meilleur score au moins bon."""
    moments = []

    for index in range(count):
        start = index * spacing_seconds * FPS
        moments.append((start, start + length_seconds * FPS, 1.0 - index * 0.01))

    return moments


def test_select_bestof_respects_maximum_duration():
    moments = make_moments(30)
    frame_count = 30 * 20 * FPS

    segments, _, _, duration = select_bestof_segments(
        moments, [], FPS, frame_count,
        min_bestof_duration=20, max_bestof_duration=30,
    )

    assert duration <= 30
    assert total_frames(segments) <= 30 * FPS
    assert_sorted_without_overlap(segments)


def test_select_bestof_reaches_minimum_with_scene_segments():
    # Un seul moment fort de 4 s : il faut compléter avec les scènes
    moments = make_moments(1)
    scenes = [(start, start + 3 * FPS) for start in range(600, 9000, 300)]
    frame_count = 9000

    segments, _, _, duration = select_bestof_segments(
        moments, scenes, FPS, frame_count,
        min_bestof_duration=20, max_bestof_duration=40,
    )

    assert duration >= 20
    assert duration <= 40
    assert_sorted_without_overlap(segments)


def test_select_bestof_never_exceeds_video_length():
    moments = make_moments(3)
    frame_count = 10 * FPS   # vidéo de 10 s

    segments, video_duration, min_duration, duration = select_bestof_segments(
        moments, [], FPS, frame_count,
        min_bestof_duration=30, max_bestof_duration=60,
    )

    assert video_duration == 10
    assert min_duration == 10
    assert all(0 <= start < end <= frame_count for start, end in segments)


def test_select_bestof_rejects_inconsistent_durations():
    with pytest.raises(ValueError):
        select_bestof_segments(
            make_moments(3), [], FPS, 60 * FPS,
            min_bestof_duration=40, max_bestof_duration=20,
        )


# --------------------------------------------------
# PRÉPARATION DES EXTRAITS
# --------------------------------------------------

from app.highlight_detection import prepare_clip, snap_to_cut, subtract_intervals


def test_prepare_clip_adds_padding():
    start, end = prepare_clip(300, 330, FPS, 9000, padding_seconds=0.5)

    assert (start, end) == (285, 345)


def test_prepare_clip_enforces_minimum_length_around_center():
    start, end = prepare_clip(300, 306, FPS, 9000, min_clip_seconds=2)

    assert end - start == 60
    assert start < 303 < end


def test_prepare_clip_stays_inside_video():
    start, end = prepare_clip(2, 10, FPS, 9000, padding_seconds=1)

    assert start == 0
    assert end - start == 68   # décalé plutôt que raccourci

    start, end = prepare_clip(8990, 8999, FPS, 9000, padding_seconds=1)

    assert end == 9000


def test_prepare_clip_snaps_to_nearby_scene_cuts():
    start, end = prepare_clip(
        300, 400, FPS, 9000,
        scene_cuts=[290, 410, 1000],
        snap_tolerance_seconds=0.5,
    )

    assert (start, end) == (290, 410)


def test_snap_ignores_far_cuts():
    assert snap_to_cut(300, [500], tolerance_frames=15) == 300
    assert snap_to_cut(300, [], tolerance_frames=15) == 300


def test_subtract_intervals():
    pieces = subtract_intervals(0, 100, [(20, 30), (50, 60)])

    assert pieces == [(0, 20), (30, 50), (60, 100)]


def test_overlapping_padded_moments_are_not_lost():
    # Deux moments proches : avec la marge, leurs extraits se chevauchent.
    # Le second doit être ajouté en partie, pas ignoré complètement.
    moments = [(300, 360, 1.0), (380, 440, 0.9)]

    segments, _, _, _ = select_bestof_segments(
        moments, [], FPS, 9000,
        min_bestof_duration=1, max_bestof_duration=60,
        padding_seconds=1, merge_gap_seconds=0,
    )

    covered = total_frames(segments)

    assert covered >= (440 + 30) - (300 - 30)   # tout est couvert
    assert_sorted_without_overlap(segments)


def test_filler_scenes_are_ranked_by_score():
    scores = np.zeros(3000)
    scores[2000:2090] = 1.0           # la scène la plus intéressante est tardive

    scenes = [(0, 90), (1000, 1090), (2000, 2090)]

    segments, _, _, _ = select_bestof_segments(
        [], scenes, FPS, 3000,
        min_bestof_duration=3, max_bestof_duration=3,
        score_signal=scores,
    )

    assert segments == [(2000, 2090)]


# --------------------------------------------------
# SEUIL LOCAL
# --------------------------------------------------

def test_local_threshold_finds_highlights_in_calm_passages():
    # 1re minute très agitée, 2e minute calme avec un petit temps fort
    rng = np.random.default_rng(0)
    signal = np.concatenate([
        0.6 + 0.3 * rng.random(60 * FPS),
        0.05 + 0.01 * rng.random(60 * FPS),
    ])
    signal[90 * FPS: 92 * FPS] = 0.4   # temps fort du passage calme

    global_moments, _, _ = detect_highlights(signal, FPS)
    local_moments, _, threshold = detect_highlights(
        signal, FPS, local_window_seconds=30
    )

    def finds_calm_highlight(moments):
        return any(88 * FPS <= start <= 92 * FPS for start, _, _ in moments)

    assert not finds_calm_highlight(global_moments)   # écrasé par la 1re minute
    assert finds_calm_highlight(local_moments)
    assert len(threshold) == len(signal)               # un seuil par image


def test_local_threshold_ignores_noise_in_flat_passages():
    rng = np.random.default_rng(1)
    signal = 0.1 + 0.001 * rng.random(120 * FPS)   # bruit faible, aucun temps fort

    moments, _, _ = detect_highlights(signal, FPS, local_window_seconds=30)

    # Le plancher d'écart-type évite de prendre le bruit pour des moments forts
    assert len(moments) <= 3
