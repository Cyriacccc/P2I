import subprocess

import numpy as np
from imageio_ffmpeg import get_ffmpeg_exe


AUDIO_SAMPLE_RATE = 22050


# Calcule un score audio (énergie) par frame vidéo
def compute_audio_scores(
    video_path,
    fps,
    progress_callback=None,
    expected_frames=None,
):
    """
    Lit la piste audio en flux (mono, 22050 Hz) avec ffmpeg et calcule
    l'énergie moyenne de chaque tranche correspondant à une frame vidéo.

    Le signal n'est jamais chargé entièrement en mémoire : cela évite
    de saturer la RAM des petits serveurs (ex. 512 Mo sur Render).
    """
    # Nombre d'échantillons audio correspondant à une frame vidéo
    samples_per_frame = int(AUDIO_SAMPLE_RATE / fps)

    if samples_per_frame <= 0:
        return np.array([])

    command = [
        get_ffmpeg_exe(),
        "-v", "error",
        "-i", str(video_path),
        "-vn",                          # ignorer la vidéo
        "-ac", "1",                     # conversion en mono
        "-ar", str(AUDIO_SAMPLE_RATE),  # rééchantillonnage
        "-f", "s16le",                  # PCM 16 bits brut
        "-",
    ]

    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )

    audio_scores = []
    chunk_bytes = samples_per_frame * 2  # 2 octets par échantillon int16

    try:
        while True:
            raw = process.stdout.read(chunk_bytes)

            if not raw:
                break

            # Ignore un éventuel octet orphelin en fin de flux
            raw = raw[: len(raw) - (len(raw) % 2)]

            if not raw:
                break

            chunk = np.frombuffer(raw, dtype=np.int16).astype(np.float32)

            # Énergie moyenne (ramenée à l'échelle [-1, 1])
            energy = np.mean(np.abs(chunk)) / 32768.0
            audio_scores.append(energy)

            # Progression, environ tous les 2 %
            if progress_callback is not None and expected_frames:
                step = max(1, expected_frames // 50)

                if len(audio_scores) % step == 0:
                    progress_callback(len(audio_scores) / expected_frames)

    finally:
        process.stdout.close()
        # Arrête ffmpeg s'il tourne encore (ex. annulation)
        if process.poll() is None:
            process.kill()
        process.wait()

    if not audio_scores:
        # ffmpeg ne produit rien quand la vidéo n'a pas de piste audio
        print("⚠️ Pas de piste audio détectée")
        return np.array([])

    # Retourne un tableau contenant un score audio par frame
    return np.array(audio_scores)
