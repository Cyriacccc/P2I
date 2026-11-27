import csv
import json
import os
from pathlib import Path

import numpy as np

from app.analyze_audio import compute_audio_scores
from app.export import export_best_of
from app.highlight_detection import (
    detect_highlights,
    prepare_clip,
    select_bestof_segments,
)
from app.thumbnail import generate_thumbnail
from app.utils import normalize_signal
from app.video_analysis import (
    build_scene_segments,
    compute_motion_scores,
    detect_scene_cuts,
)
from app.visualisation import (
    save_audio_plot,
    save_combined_plot,
    save_motion_plot,
)

# PARAMÈTRES GLOBAUX

AUDIO_WEIGHT = 0.3
VIDEO_WEIGHT = 0.7

MIN_CUT_GAP_SECONDS = 0.5
MIN_HIGHLIGHT_DURATION_SECONDS = 0.5
MAX_SCENE_DURATION_SECONDS = 3.0
MIN_BESTOF_MOMENTS = 5
MERGE_GAP_SECONDS = 1.0

# Lissage du score fusionné (en secondes, indépendant de la cadence)
SMOOTHING_SECONDS = 0.25

# Seuil des moments forts calculé sur une fenêtre glissante (0 = global).
# Légèrement meilleur sur les vidéos de démonstration (voir evaluate.py).
LOCAL_WINDOW_SECONDS = float(os.environ.get("LOCAL_WINDOW_SECONDS", "30"))

# Part des attaques sonores (flux spectral) dans le score audio
# (0 = volume seul). Désactivé par défaut tant que l'évaluation sur de
# vraies vidéos annotées n'a pas montré de gain (voir evaluate.py).
ONSET_WEIGHT = float(os.environ.get("ONSET_WEIGHT", "0"))

# Préparation des extraits (voir highlight_detection.prepare_clip)
CLIP_PADDING_SECONDS = 0.5      # marge avant et après chaque moment fort
MIN_CLIP_SECONDS = 1.5          # durée minimale d'un extrait
SNAP_TOLERANCE_SECONDS = 0.5    # calage sur une coupure de scène proche

CSV_FILENAME = "scene_cuts.csv"
PLAN_FILENAME = "plan.json"


# AFFICHAGE DES STATISTIQUES

def print_video_stats(mean_motion, std_motion, k_video_cut, threshold, scene_cuts):
    print("\n🎬 ANALYSE VIDÉO")
    print(f"Moyenne : {mean_motion:.2f}")
    print(f"Écart-type : {std_motion:.2f}")
    print(f"k_video_cut : {k_video_cut:.2f}")
    print(f"Seuil : {threshold:.2f}")
    print(f"Coupures : {len(scene_cuts)}")


def print_audio_stats(mean_audio, std_audio, k_audio, audio_threshold, audio_peaks):
    print("\n🔊 ANALYSE AUDIO")
    print(f"Moyenne : {mean_audio:.2f}")
    print(f"Écart-type : {std_audio:.2f}")
    print(f"k_audio : {k_audio:.2f}")
    print(f"Seuil : {audio_threshold:.2f}")
    print(f"Pics : {len(audio_peaks)}")


def print_bestof_stats(selected_moments, video_duration, min_bestof_duration, current_duration):
    print("\n🎬 BEST-OF")
    print(f"Segments : {len(selected_moments)}")
    print(f"Durée vidéo : {video_duration:.2f}s")
    print(f"Durée min : {min_bestof_duration:.2f}s")
    print(f"Durée finale : {current_duration:.2f}s")


# EXPORT CSV

def export_scene_cuts_csv(output_dir, scene_cuts, motion_array, fps):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / CSV_FILENAME

    with open(output_path, mode="w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["frame_index", "time_seconds", "motion_score"])

        for index in scene_cuts:
            time_sec = index / fps
            writer.writerow([index, time_sec, motion_array[index]])

    print(f"📄 CSV exporté : {output_path}")


# --------------------------------------------------
# ÉTAPE 1 : SIGNAUX (la partie longue, indépendante des réglages)
# --------------------------------------------------

def compute_signals(video_path, report=None, stage=None):
    """
    Calcule les signaux bruts de la vidéo : mouvement et énergie audio,
    un score par image analysée. Ne dépend d'aucun réglage : on peut donc
    les réutiliser pour tester plusieurs réglages (voir evaluate.py).
    """
    report = report or (lambda message=None, percent=None: None)
    stage = stage or (lambda start, end: None)

    # Analyse vidéo (0 → 55 %)
    report("Analyse du mouvement...", 0)
    motion_array, fps, frame_count = compute_motion_scores(
        video_path,
        progress_callback=stage(0, 55),
    )

    if motion_array is None or len(motion_array) == 0:
        raise ValueError("Impossible d'analyser cette vidéo.")

    # Analyse audio (55 → 65 %)
    report("Analyse du son...", 55)
    audio_array, onset_array = compute_audio_scores(
        video_path,
        fps,
        progress_callback=stage(55, 65),
        expected_frames=frame_count,
        with_onsets=True,
    )

    print("Taille motion_array :", len(motion_array))
    print("Taille audio_array :", len(audio_array))

    return {
        "motion_array": motion_array,
        "audio_array": audio_array,
        "onset_array": onset_array,
        "fps": fps,
        "frame_count": frame_count,
    }


# --------------------------------------------------
# ÉTAPE 2 : PLAN DU BEST OF (rapide, dépend des réglages)
# --------------------------------------------------

def plan_bestof(
    signals,
    k_audio=0.7,
    k_video_cut=2.0,
    k_video_highlight=0.7,
    audio_weight=AUDIO_WEIGHT,
    video_weight=VIDEO_WEIGHT,
    max_scene_duration=MAX_SCENE_DURATION_SECONDS,
    min_bestof_duration=30.0,
    max_bestof_duration=60.0,
    verbose=True,
    local_window_seconds=LOCAL_WINDOW_SECONDS,
    onset_weight=ONSET_WEIGHT,
):
    """Choisit les extraits du Best Of à partir des signaux et des réglages."""
    motion_array = signals["motion_array"]
    audio_array = signals["audio_array"]
    onset_array = signals.get("onset_array", np.array([]))
    fps = signals["fps"]
    frame_count = signals["frame_count"]

    # Alignement et normalisation des signaux
    if len(audio_array) > 0:
        min_length = min(len(motion_array), len(audio_array))
        motion_array = motion_array[:min_length]
        audio_array = audio_array[:min_length]

        motion_norm = normalize_signal(motion_array)
        audio_norm = normalize_signal(audio_array)

        # Score audio : volume, complété par les attaques sonores
        if onset_weight > 0 and len(onset_array) >= min_length:
            onset_norm = normalize_signal(onset_array[:min_length])
            audio_norm = normalize_signal(
                (1 - onset_weight) * audio_norm + onset_weight * onset_norm
            )

        # Seuil audio
        audio_threshold = np.mean(audio_norm) + k_audio * np.std(audio_norm)
        audio_peaks = np.where(audio_norm > audio_threshold)[0]

        mean_audio = np.mean(audio_norm)
        std_audio = np.std(audio_norm)

        # Ne conserver que les périodes dépassant le seuil audio
        audio_for_fusion = np.where(audio_norm > audio_threshold, audio_norm, 0.0)

        # Normaliser les poids pour que leur somme fasse 1
        total_weight = audio_weight + video_weight

        if audio_weight < 0 or video_weight < 0 or total_weight <= 0:
            raise ValueError(
                "Les poids audio et vidéo doivent être positifs "
                "ou nuls, avec au moins un poids positif."
            )

        combined_array = (
            video_weight / total_weight * motion_norm
            + audio_weight / total_weight * audio_for_fusion
        )

    else:
        # Sans piste audio exploitable, l'analyse repose sur le signal visuel
        motion_norm = normalize_signal(motion_array)
        audio_norm = np.array([])

        audio_threshold = 0
        audio_peaks = []
        mean_audio = 0
        std_audio = 0

        combined_array = motion_norm

    # Détection des coupures
    mean_motion, std_motion, threshold, scene_cuts = detect_scene_cuts(
        motion_array,
        fps,
        k_video_cut=k_video_cut,
        min_gap_seconds=MIN_CUT_GAP_SECONDS,
    )

    scene_segments = build_scene_segments(
        scene_cuts,
        fps,
        max_scene_duration=max_scene_duration,
    )

    if verbose:
        print("✅ Analyse terminée")
        print_video_stats(mean_motion, std_motion, k_video_cut, threshold, scene_cuts)
        print_audio_stats(mean_audio, std_audio, k_audio, audio_threshold, audio_peaks)

    # Détection des moments forts
    window_size = max(3, int(round(SMOOTHING_SECONDS * fps)))

    moments, smoothed_motion, dynamic_threshold = detect_highlights(
        combined_array,
        fps,
        k_video_highlight=k_video_highlight,
        min_duration_seconds=MIN_HIGHLIGHT_DURATION_SECONDS,
        window_size=window_size,
        local_window_seconds=local_window_seconds,
    )

    if verbose:
        print("\n🧠 ANALYSE FUSION")
        print(f"Seuil (moyen) : {np.mean(dynamic_threshold):.2f}")
        print(f"k_highlight : {k_video_highlight:.2f}")

        print("\n🎯 Moments forts :")
        for start, end, score in moments:
            print(f"- {start/fps:.2f}s → {end/fps:.2f}s | {score:.2f}")

    clip_options = {
        "padding_seconds": CLIP_PADDING_SECONDS,
        "min_clip_seconds": MIN_CLIP_SECONDS,
        "scene_cuts": scene_cuts,
        "snap_tolerance_seconds": SNAP_TOLERANCE_SECONDS,
    }

    # Sélection des segments du Best Of
    (
        selected_moments,
        video_duration,
        min_duration,
        current_duration,
    ) = select_bestof_segments(
        moments,
        scene_segments,
        fps,
        frame_count,
        min_moments=MIN_BESTOF_MOMENTS,
        merge_gap_seconds=MERGE_GAP_SECONDS,
        min_bestof_duration=min_bestof_duration,
        max_bestof_duration=max_bestof_duration,
        score_signal=smoothed_motion,
        **clip_options,
    )

    if verbose:
        print_bestof_stats(selected_moments, video_duration, min_duration, current_duration)

    # Extraits proposés dans l'interface : ceux retenus, plus les autres
    # moments forts détectés (que l'utilisateur peut ajouter à la main).
    candidates = [(start, end, True) for start, end in selected_moments]

    for start, end, _ in moments:
        clip_start, clip_end = prepare_clip(start, end, fps, frame_count, **clip_options)

        overlaps = any(
            clip_start < other_end and clip_end > other_start
            for other_start, other_end, _ in candidates
        )

        if not overlaps and clip_end > clip_start:
            candidates.append((clip_start, clip_end, False))

    candidates.sort()

    return {
        "fps": fps,
        "frame_count": frame_count,
        "has_audio": len(audio_array) > 0,
        "motion_array": motion_array,
        "motion_norm": motion_norm,
        "audio_norm": audio_norm,
        "audio_threshold": audio_threshold,
        "audio_peaks": audio_peaks,
        "cut_threshold": threshold,
        "scene_cuts": scene_cuts,
        "moments": moments,
        "smoothed": smoothed_motion,
        "highlight_threshold": dynamic_threshold,
        "selected": selected_moments,
        "candidates": candidates,
        "video_duration": video_duration,
        "duration": current_duration,
    }


def plan_summary(plan):
    """Version JSON du plan (en secondes) pour l'interface web."""
    fps = plan["fps"]
    smoothed = plan["smoothed"]

    def score(start, end):
        piece = smoothed[start:end]
        return round(float(np.mean(piece)), 3) if len(piece) else 0.0

    return {
        "video_duration": round(plan["video_duration"], 3),
        "has_audio": bool(plan["has_audio"]),
        "candidates": [
            {
                "start": round(start / fps, 3),
                "end": round(end / fps, 3),
                "selected": selected,
                "score": score(start, end),
            }
            for start, end, selected in plan["candidates"]
        ],
    }


def save_artifacts(plan, artifacts_dir):
    """CSV, graphiques et plan.json. Ne fait jamais échouer la génération."""
    fps = plan["fps"]

    try:
        export_scene_cuts_csv(artifacts_dir, plan["scene_cuts"], plan["motion_array"], fps)
        save_motion_plot(
            artifacts_dir, plan["motion_norm"], plan["cut_threshold"],
            plan["scene_cuts"], fps=fps,
        )
        save_audio_plot(
            artifacts_dir, plan["audio_norm"], plan["audio_threshold"],
            plan["audio_peaks"], fps=fps,
        )
        save_combined_plot(
            artifacts_dir, plan["smoothed"], plan["highlight_threshold"],
            fps=fps, selected_segments=plan["selected"],
        )

    except Exception as error:
        print(f"⚠️ Fichiers d'analyse non générés : {error!r}", flush=True)

    with open(Path(artifacts_dir) / PLAN_FILENAME, "w", encoding="utf-8") as file:
        json.dump(plan_summary(plan), file)


# --------------------------------------------------
# FONCTION PRINCIPALE
# --------------------------------------------------

def analyze_video(
    video_path: str,
    k_audio=0.7,
    k_video_cut=2.0,
    k_video_highlight=0.7,
    output_name="best_of.mp4",
    artifacts_dir=None,
    audio_weight=AUDIO_WEIGHT,
    video_weight=VIDEO_WEIGHT,
    max_scene_duration=MAX_SCENE_DURATION_SECONDS,
    min_bestof_duration=30.0,
    max_bestof_duration=60.0,
    progress_callback=None,
    output_format="original",
):
    def report(message=None, percent=None):
        """Transmet l'étape en cours et l'avancement global (0 à 100 %)."""
        if message is not None:
            print(f"▶️ {message}", flush=True)
        if progress_callback is not None:
            progress_callback(message, percent)

    def stage(start, end):
        """Convertit l'avancement d'une étape (0 à 1) en pourcentage global."""
        return lambda fraction: report(
            percent=round(start + (end - start) * min(max(fraction, 0), 1))
        )

    # 1. Signaux (0 → 65 %)
    signals = compute_signals(video_path, report, stage)

    # 2. Plan du Best Of (65 → 75 %)
    report("Détection des moments forts...", 70)
    plan = plan_bestof(
        signals,
        k_audio=k_audio,
        k_video_cut=k_video_cut,
        k_video_highlight=k_video_highlight,
        audio_weight=audio_weight,
        video_weight=video_weight,
        max_scene_duration=max_scene_duration,
        min_bestof_duration=min_bestof_duration,
        max_bestof_duration=max_bestof_duration,
    )

    # 3. Fichiers d'analyse
    if artifacts_dir is None:
        artifacts_dir = Path(__file__).resolve().parent.parent / "outputs"
    else:
        artifacts_dir = Path(artifacts_dir)

    artifacts_dir.mkdir(parents=True, exist_ok=True)
    save_artifacts(plan, artifacts_dir)

    # 4. Export du Best Of (75 → 100 %)
    report("Montage et encodage du Best Of...", 75)
    output_path = export_best_of(
        video_path,
        plan["selected"],
        output_name=output_name,
        fps=plan["fps"],
        has_audio=plan["has_audio"],
        progress_callback=stage(75, 99),
        output_format=output_format,
    )

    # 5. Miniature
    if len(plan["moments"]) > 0:
        try:
            generate_thumbnail(
                video_path,
                plan["moments"][0],
                plan["motion_array"],
                output_dir=artifacts_dir,
                fps=plan["fps"],
            )
        except Exception as error:
            print(f"⚠️ Miniature non générée : {error!r}", flush=True)
    else:
        print("⚠️ Pas de miniature (aucun moment fort)")

    # Retourne le chemin du fichier généré au serveur web
    return str(output_path)
