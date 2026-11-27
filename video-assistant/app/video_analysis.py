import os
import subprocess

# Limite les threads de décodage d'OpenCV : dans un conteneur, il en crée
# un par cœur de la machine hôte, ce qui fait exploser la mémoire.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "threads;1")

import cv2
import numpy as np
from imageio_ffmpeg import get_ffmpeg_exe

from app.utils import normalize_signal

# Taille fixe des images analysées. Les vidéos sont réduites par ffmpeg
# avant d'arriver dans Python : mémoire et calcul restent faibles quelle
# que soit la résolution d'origine (HD, 4K...). Les scores étant
# normalisés ensuite, la détection reste équivalente.
ANALYSIS_WIDTH = 640
ANALYSIS_HEIGHT = 360

# Images par seconde analysées. Pour repérer des moments forts, 12 images/s
# suffisent largement et l'analyse est 2 à 5 fois plus rapide qu'en
# décodant toutes les images (24 à 60 par seconde). Le montage final,
# lui, utilise toujours toutes les images de la vidéo d'origine.
ANALYSIS_FPS = float(os.environ.get("ANALYSIS_FPS", "12"))
DECODE_THREADS = os.environ.get("DECODE_THREADS", "1")


def read_video_metadata(video_path):
    """Lit le FPS et le nombre de frames annoncés (sans décoder la vidéo)."""
    cap = cv2.VideoCapture(str(video_path))

    if not cap.isOpened():
        return None, 0

    fps = cap.get(cv2.CAP_PROP_FPS)
    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()

    # Valeur de secours si les métadonnées ne donnent pas de FPS valide
    if not fps or fps <= 0 or fps > 240:
        fps = 30.0

    return fps, frame_count


def iter_gray_frames(video_path, fps):
    """
    Décode la vidéo avec ffmpeg et renvoie les frames une par une,
    en niveaux de gris et réduites à ANALYSIS_WIDTH x ANALYSIS_HEIGHT.
    Le filtre fps garantit que l'indice de frame correspond à t * fps.
    """
    frame_size = ANALYSIS_WIDTH * ANALYSIS_HEIGHT

    command = [
        get_ffmpeg_exe(),
        "-v", "error",
        "-threads", DECODE_THREADS,
        "-i", str(video_path),
        "-an",
        "-vf", (
            f"fps={fps},"
            f"scale={ANALYSIS_WIDTH}:{ANALYSIS_HEIGHT}:flags=area,"
            "format=gray"
        ),
        "-f", "rawvideo",
        "-",
    ]

    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        bufsize=frame_size * 4,
    )

    try:
        while True:
            raw = process.stdout.read(frame_size)

            if len(raw) < frame_size:
                break

            yield np.frombuffer(raw, dtype=np.uint8).reshape(
                ANALYSIS_HEIGHT, ANALYSIS_WIDTH
            )

    finally:
        process.stdout.close()
        process.kill()
        process.wait()


def gray_histogram(gray):
    hist = cv2.calcHist([gray], [0], None, [256], [0, 256])
    return cv2.normalize(hist, hist).flatten()


# Calcule un score de mouvement pour chaque frame de la vidéo
def compute_motion_scores(video_path, progress_callback=None):
    source_fps, source_frame_count = read_video_metadata(video_path)

    # Vérifie que la vidéo peut bien être ouverte
    if source_fps is None:
        print("❌ Impossible d'ouvrir la vidéo")
        return None, None, None

    fps = min(source_fps, ANALYSIS_FPS) if ANALYSIS_FPS > 0 else source_fps

    # Nombre d'images attendues à la cadence d'analyse
    frame_count = int(source_frame_count * fps / source_fps)

    print("📊 Analyse en cours...", flush=True)
    print(f"Frames à analyser : {frame_count}")
    print(f"FPS source : {source_fps} | FPS d'analyse : {fps}")

    frames = iter_gray_frames(video_path, fps)

    # Lecture de la première frame, utilisée comme référence initiale
    prev_gray = next(frames, None)

    if prev_gray is None:
        print("❌ Impossible de lire la première frame")
        return None, None, None

    # Histogramme initial pour comparer les variations visuelles globales
    prev_hist = gray_histogram(prev_gray)

    frame_index = 1
    motion_scores = []

    last_percent = -1

    for gray in frames:
        # Progression (signalée à chaque nouveau pourcent)
        if frame_count > 0:
            percent = int(frame_index * 100 / frame_count)

            if percent != last_percent:
                last_percent = percent

                if progress_callback is not None:
                    progress_callback(frame_index / frame_count)

                if percent % 10 == 0:
                    print(f"Progression : {percent} %", flush=True)

        # Histogramme de la frame courante
        hist = gray_histogram(gray)

        # Différence pixel à pixel entre deux frames successives
        diff = cv2.absdiff(prev_gray, gray)
        motion_score = np.mean(diff)

        # Différence entre histogrammes pour détecter les changements visuels globaux
        hist_diff = cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA)
        # Score fusionné : mouvement local + variation globale d'apparence
        combined_score = motion_score + hist_diff * 50
        motion_scores.append(combined_score)
        # Mise à jour des références pour l'itération suivante
        prev_hist = hist
        prev_gray = gray
        frame_index += 1

    # Conversion en tableau NumPy pour faciliter les traitements ultérieurs
    motion_array = np.array(motion_scores)

    # Nombre de frames réellement lues (les métadonnées sont parfois fausses)
    frame_count = frame_index

    return motion_array, fps, frame_count

# Détecte les coupures de scène à partir des pics du signal de mouvement
def detect_scene_cuts(motion_array, fps, k_video_cut=2.0, min_gap_seconds=0.5):
    # Normalisation du signal pour rendre le seuil plus robuste
    motion_norm = normalize_signal(motion_array)

    # Calcul d'un seuil dynamique basé sur la moyenne et l'écart-type
    mean_motion = np.mean(motion_norm)
    std_motion = np.std(motion_norm)
    threshold = mean_motion + k_video_cut * std_motion
    raw_cuts = np.where(motion_norm > threshold)[0]

    scene_cuts = []
    min_gap = int(fps * min_gap_seconds)  # écart minimal entre deux coupures
    last_cut = -min_gap

    # Filtre les coupures trop proches pour éviter les doublons
    for cut in raw_cuts:
        if cut - last_cut >= min_gap:
            scene_cuts.append(cut)
            last_cut = cut

    return mean_motion, std_motion, threshold, scene_cuts

# Construit des segments de scène exploitables à partir des coupures détectées
def build_scene_segments(scene_cuts, fps, max_scene_duration=3.0):
    scene_segments = []
    max_scene_frames = int(max_scene_duration * fps)

    # Chaque segment est défini entre deux coupures successives
    for i in range(len(scene_cuts) - 1):
        start = scene_cuts[i]
        end = scene_cuts[i + 1]

        if end > start:
            # Limite la durée maximale d'une scène pour garder un montage dynamique
            if (end - start) > max_scene_frames:
                end = start + max_scene_frames

            scene_segments.append((start, end))

    return scene_segments
