import os
from pathlib import Path

# Limite les threads de décodage d'OpenCV (mémoire dans un conteneur)
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "threads;1")

import cv2
import numpy as np


# Génère une miniature (thumbnail) représentative d'un moment fort de la vidéo
def generate_thumbnail(video_path, moment, motion_array, output_dir=None, fps=None):
    start, end, score = moment

    # Sélection de la frame la plus "intense" (score maximal) dans le segment.
    # motion_array[i] compare les frames i et i + 1 : le score décrit donc
    # la frame i + 1, d'où le décalage de 1.
    best_frame = start + int(np.argmax(motion_array[start:end])) + 1

    # Ouverture de la vidéo et positionnement sur la frame sélectionnée
    # Positionnement par le temps : l'analyse peut se faire à une cadence
    # différente de celle de la vidéo (voir ANALYSIS_FPS).
    cap = cv2.VideoCapture(str(video_path))

    if fps:
        cap.set(cv2.CAP_PROP_POS_MSEC, best_frame / fps * 1000)
    else:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(best_frame))

    ret, frame = cap.read()

    if ret:
        # Construction du chemin de sortie (dossier outputs à la racine du projet)
        if output_dir is None:
           base_path = Path(__file__).resolve().parent.parent
           output_dir = base_path / "outputs"
        else:
           output_dir = Path(output_dir)

        output_dir.mkdir(parents=True, exist_ok=True)
        output_path = output_dir / "thumbnail.png"
        # Sauvegarde de l'image extraite
        cv2.imwrite(str(output_path), frame)
        print("🖼️ Miniature générée :", output_path)
    # Libération des ressources vidéo
    cap.release()
