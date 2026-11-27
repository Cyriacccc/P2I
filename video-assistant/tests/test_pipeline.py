"""
Test de bout en bout avec le vrai ffmpeg : génère une petite vidéo,
l'analyse et produit un Best Of. Sur GitHub Actions (Linux), il reproduit
les conditions de Render.
"""

import subprocess

import pytest
from imageio_ffmpeg import get_ffmpeg_exe

import app.export as export
from app.analyze_video import analyze_video


def media_info(path):
    """Sortie texte de `ffmpeg -i` (durée, flux)."""
    result = subprocess.run(
        [get_ffmpeg_exe(), "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
    )
    return result.stderr


@pytest.fixture(scope="module")
def sample_video(tmp_path_factory):
    """Vidéo de 20 s avec un son fort 1 s sur 5 (des « moments forts »)."""
    path = tmp_path_factory.mktemp("video") / "sample.mp4"

    subprocess.run(
        [
            get_ffmpeg_exe(), "-v", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=20",
            "-f", "lavfi", "-i",
            "sine=frequency=440:duration=20,"
            "volume='if(lt(mod(t,5),1),1,0.05)':eval=frame",
            "-c:v", "libx264", "-preset", "ultrafast",
            "-c:a", "aac", "-shortest",
            str(path),
        ],
        check=True,
    )

    return path


@pytest.mark.parametrize(
    ("output_format", "expected_size"),
    [("original", "640x360"), ("vertical", "202x360")],
)
def test_full_pipeline(sample_video, tmp_path, monkeypatch, output_format, expected_size):
    # Le Best Of est écrit dans outputs/ : on le redirige vers tmp_path
    monkeypatch.setattr(export, "__file__", str(tmp_path / "app" / "export.py"))

    progress = []

    output = analyze_video(
        str(sample_video),
        output_name="best_of.mp4",
        artifacts_dir=tmp_path / "artifacts",
        min_bestof_duration=5,
        max_bestof_duration=8,
        progress_callback=lambda message, percent: progress.append(percent),
        output_format=output_format,
    )

    info = media_info(output)

    assert "Video: h264" in info
    assert "Audio: aac" in info
    assert expected_size in info

    # Fichiers d'analyse produits
    for name in ("combined_plot.png", "motion_plot.png", "audio_plot.png", "plan.json"):
        assert (tmp_path / "artifacts" / name).is_file()

    # La progression avance jusqu'au montage
    percents = [p for p in progress if p is not None]
    assert percents and max(percents) >= 75


def test_audio_onsets_peak_when_sound_starts(sample_video):
    from app.analyze_audio import compute_audio_scores

    fps = 12
    energy, onsets = compute_audio_scores(str(sample_video), fps, with_onsets=True)

    assert len(energy) == len(onsets) > 0

    # Le son devient fort à t = 5, 10 et 15 s : les plus fortes attaques
    # doivent se trouver à ces instants (à une demi-seconde près).
    top = sorted(range(len(onsets)), key=lambda i: onsets[i], reverse=True)[:6]
    near_peaks = {
        round(index / fps) + offset for index in top for offset in (-1, 0, 1)
    }

    assert {5, 10, 15} <= near_peaks
