import os
import subprocess
import tempfile
from pathlib import Path

from imageio_ffmpeg import get_ffmpeg_exe

from app.video_analysis import read_video_metadata

# Réglages d'encodage modifiables par variables d'environnement.
# Valeurs par défaut adaptées à un petit serveur (peu de CPU et de RAM).
EXPORT_PRESET = os.environ.get("EXPORT_PRESET", "veryfast")
EXPORT_THREADS = os.environ.get("EXPORT_THREADS", "1")
# Plus grand côté de la vidéo exportée (1280 = 720p en paysage).
EXPORT_MAX_SIZE = int(os.environ.get("EXPORT_MAX_SIZE", "1280"))

# Durée du fondu sonore appliqué à chaque raccord (évite les « clics »)
AUDIO_FADE_SECONDS = 0.08

# Recadrage centré selon le format demandé (iw/ih : taille d'origine)
OUTPUT_FORMATS = {
    "original": None,
    "vertical": "crop=w='min(iw\\,ih*9/16)':h='min(ih\\,iw*16/9)'",
    "square": "crop=w='min(iw\\,ih)':h='min(iw\\,ih)'",
}


def audio_fade_expression(segments, fade=AUDIO_FADE_SECONDS):
    """
    Expression ffmpeg du volume : 1 partout, avec une descente puis une
    remontée très courtes autour de chaque raccord du Best Of (et au début
    et à la fin). Les temps sont ceux de la vidéo montée.
    """
    total = sum(end - start for start, end in segments)

    factors = [
        f"min(1\\,t/{fade})",
        f"min(1\\,max(0\\,{total:.3f}-t)/{fade})",
    ]

    elapsed = 0.0

    for start, end in segments[:-1]:
        elapsed += end - start
        factors.append(f"min(1\\,abs(t-{elapsed:.3f})/{fade})")

    return "*".join(factors)


def export_best_of(
    video_path,
    moments,
    output_name="best_of.mp4",
    fps=30.0,
    has_audio=True,
    progress_callback=None,
    output_format="original",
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

    # Cadence de la vidéo d'origine, imposée à la sortie : sans elle,
    # certaines versions de ffmpeg (dont celle de Render) sortent à 25 i/s
    # et dupliquent des images après la sélection des extraits.
    source_fps, _ = read_video_metadata(video_path)

    crop = OUTPUT_FORMATS.get(output_format)

    video_filter = (
        f"select='{condition}',"
        "setpts=N/FRAME_RATE/TB,"
        + (f"{crop}," if crop else "")
        + f"scale=w='min(iw\\,{EXPORT_MAX_SIZE})':h='min(ih\\,{EXPORT_MAX_SIZE})'"
        ":force_original_aspect_ratio=decrease:force_divisible_by=2,"
        "format=yuv420p"
    )

    command = [
        get_ffmpeg_exe(),
        "-v", "error",
        "-nostats",
        "-progress", "pipe:1",  # avancement écrit sur la sortie standard
        "-y",
        "-threads", EXPORT_THREADS,
        "-i", str(video_path),
        "-vf", video_filter,
    ]

    if has_audio:
        command += [
            "-af", (
                f"aselect='{condition}',asetpts=N/SR/TB,"
                f"volume='{audio_fade_expression(segments)}':eval=frame"
            ),
            "-c:a", "aac",
            "-b:a", "128k",
        ]
    else:
        command += ["-an"]

    if source_fps:
        command += ["-r", f"{source_fps:.3f}"]

    command += [
        "-c:v", "libx264",
        "-preset", EXPORT_PRESET,
        "-crf", "23",
        "-threads", EXPORT_THREADS,
        "-movflags", "+faststart",
        str(output_path),
    ]

    total_seconds = sum(end - start for start, end in segments)

    # Les erreurs vont dans un fichier temporaire : un tube non lu
    # pourrait se remplir et bloquer ffmpeg.
    with tempfile.TemporaryFile(mode="w+b") as error_file:
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=error_file,
            text=True,
            errors="replace",
        )

        try:
            # ffmpeg écrit des lignes « clé=valeur », dont out_time_us
            # (durée déjà encodée, en microsecondes).
            for line in process.stdout:
                key, _, value = line.strip().partition("=")

                if (
                    key == "out_time_us"
                    and progress_callback is not None
                    and total_seconds > 0
                    and value.isdigit()
                ):
                    progress_callback(int(value) / 1_000_000 / total_seconds)

        except BaseException:
            # Annulation ou erreur : arrêter ffmpeg et supprimer le fichier partiel
            process.kill()
            process.wait()

            if output_path.exists():
                output_path.unlink()

            raise

        finally:
            process.stdout.close()

        returncode = process.wait()

        error_file.seek(0)
        details = error_file.read().decode("utf-8", "replace").strip()[-500:]

    if returncode != 0 or not output_path.is_file():
        raise RuntimeError(f"Échec de l'encodage ffmpeg : {details}")

    print(f"✅ Best Of exporté : {output_path}", flush=True)
    return output_path
