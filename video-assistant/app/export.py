import os
import subprocess
from pathlib import Path

from imageio_ffmpeg import get_ffmpeg_exe


# Réglages d'encodage modifiables par variables d'environnement.
# Valeurs par défaut adaptées à un petit serveur (peu de CPU et de RAM).
EXPORT_PRESET = os.environ.get("EXPORT_PRESET", "veryfast")
EXPORT_THREADS = os.environ.get("EXPORT_THREADS", "2")
# Plus grand côté de la vidéo exportée (1280 = 720p en paysage).
EXPORT_MAX_SIZE = int(os.environ.get("EXPORT_MAX_SIZE", "1280"))


def export_best_of(
    video_path,
    moments,
    output_name="best_of.mp4",
    fps=30.0,
    has_audio=True,
):
    """
    Génère un Best Of à partir des segments sélectionnés (en frames).

    Le montage est fait entièrement par ffmpeg : les passages retenus sont
    sélectionnés puis recollés dans un seul flux, sans faire transiter les
    images par Python. La mémoire utilisée reste faible et constante.
    """
    base_path = Path(__file__).resolve().parent.parent
    output_dir = base_path / "outputs"
    output_dir.mkdir(parents=True, exist_ok=True)

    output_path = output_dir / output_name

    print("🎬 Génération du Best Of avec audio...", flush=True)

    # Conversion des segments en secondes
    segments = []

    for start, end in sorted(moments):
        start_sec = max(0.0, start / fps)
        end_sec = end / fps

        if end_sec > start_sec:
            segments.append((start_sec, end_sec))

    if not segments:
        raise ValueError("Aucun segment valide à exporter.")

    # Expression ffmpeg : vraie si t appartient à l'un des segments
    condition = "+".join(
        f"between(t\\,{start:.3f}\\,{end:.3f})" for start, end in segments
    )

    video_filter = (
        f"select='{condition}',"
        "setpts=N/FRAME_RATE/TB,"
        f"scale=w='min(iw\\,{EXPORT_MAX_SIZE})':h='min(ih\\,{EXPORT_MAX_SIZE})'"
        ":force_original_aspect_ratio=decrease:force_divisible_by=2,"
        "format=yuv420p"
    )

    command = [
        get_ffmpeg_exe(),
        "-v", "error",
        "-y",
        "-threads", EXPORT_THREADS,
        "-i", str(video_path),
        "-vf", video_filter,
    ]

    if has_audio:
        command += [
            "-af", f"aselect='{condition}',asetpts=N/SR/TB",
            "-c:a", "aac",
            "-b:a", "128k",
        ]
    else:
        command += ["-an"]

    command += [
        "-c:v", "libx264",
        "-preset", EXPORT_PRESET,
        "-crf", "23",
        "-threads", EXPORT_THREADS,
        "-movflags", "+faststart",
        str(output_path),
    ]

    result = subprocess.run(
        command,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
    )

    if result.returncode != 0 or not output_path.is_file():
        details = (result.stderr or "").strip()[-500:]
        raise RuntimeError(f"Échec de l'encodage ffmpeg : {details}")

    print(f"✅ Best Of exporté : {output_path}", flush=True)
    return output_path
