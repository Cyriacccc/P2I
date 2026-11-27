import os
from pathlib import Path

from moviepy import VideoFileClip, concatenate_videoclips


# Réglages d'encodage modifiables par variables d'environnement.
# Valeurs par défaut adaptées à un petit serveur (peu de CPU et de RAM).
EXPORT_PRESET = os.environ.get("EXPORT_PRESET", "veryfast")
EXPORT_THREADS = int(os.environ.get("EXPORT_THREADS", "2"))


def export_best_of(video_path, moments, output_name="best_of.mp4", fps=None):
    """
    Génère un Best Of à partir des segments sélectionnés.

    output_name permet à l'application web d'attribuer un nom
    unique à chaque vidéo générée.

    fps doit être celui utilisé pendant l'analyse : les segments sont
    exprimés en frames et doivent être convertis avec la même valeur.
    """
    base_path = Path(__file__).resolve().parent.parent
    output_dir = base_path / "outputs"
    output_dir.mkdir(parents=True, exist_ok=True)

    output_path = output_dir / output_name

    # Fichier audio temporaire placé dans le dossier de sortie
    # (le dossier courant n'est pas forcément accessible en écriture).
    temp_audio_path = output_dir / f"{Path(output_name).stem}_temp_audio.m4a"

    print("🎬 Génération du Best Of avec audio...", flush=True)

    video = VideoFileClip(str(video_path))
    clips = []
    final_clip = None

    analysis_fps = fps or video.fps

    try:
        for start, end in moments:
            start_sec = start / analysis_fps
            end_sec = end / analysis_fps

            # Limite les segments à la durée réelle de la vidéo.
            start_sec = max(0, start_sec)
            end_sec = min(video.duration, end_sec)

            if end_sec > start_sec:
                clips.append(video.subclipped(start_sec, end_sec))

        if not clips:
            raise ValueError("Aucun segment valide à exporter.")

        final_clip = concatenate_videoclips(clips)

        final_clip.write_videofile(
            str(output_path),
            codec="libx264",
            audio_codec="aac",
            preset=EXPORT_PRESET,
            threads=EXPORT_THREADS,
            temp_audiofile=str(temp_audio_path),
            logger=None,
        )

    finally:
        if final_clip is not None:
            final_clip.close()

        for clip in clips:
            clip.close()

        video.close()

        if temp_audio_path.exists():
            try:
                temp_audio_path.unlink()
            except OSError:
                pass

    print(f"✅ Best Of exporté : {output_path}", flush=True)
    return output_path
