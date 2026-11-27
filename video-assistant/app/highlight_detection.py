import numpy as np

from app.utils import merge_close_segments, moving_average


def local_mean_std(signal, window_frames):
    """Moyenne et écart-type glissants (fenêtre centrée, bords gérés)."""
    kernel = np.ones(window_frames)
    counts = np.convolve(np.ones(len(signal)), kernel, mode="same")

    mean = np.convolve(signal, kernel, mode="same") / counts
    mean_of_squares = np.convolve(signal ** 2, kernel, mode="same") / counts
    std = np.sqrt(np.maximum(mean_of_squares - mean ** 2, 0.0))

    return mean, std


# Part minimale de l'écart-type global conservée par le seuil local :
# dans un passage très calme, l'écart-type local est presque nul et le
# moindre bruit dépasserait sinon le seuil.
LOCAL_STD_FLOOR = 0.5


# Détection des moments forts basés sur le score fusionné
def detect_highlights(
    combined_array,
    fps,
    k_video_highlight=0.7,
    min_duration_seconds=0.5,
    window_size=7,
    local_window_seconds=0.0,
):
    """
    Repère les passages où le score lissé dépasse un seuil moyenne + k × écart-type.

    local_window_seconds = 0 : seuil global, calculé sur toute la vidéo.
    local_window_seconds > 0 : seuil local, calculé sur une fenêtre glissante.
    Un moment fort est alors ce qui se distingue de son voisinage : les temps
    forts d'un passage calme ne sont plus écrasés par un passage très agité
    ailleurs dans la vidéo. Renvoie dans ce cas un seuil par image.
    """
    # Lissage du signal pour réduire le bruit et éviter les faux pics
    smoothed_motion = moving_average(combined_array, window_size=window_size)

    global_mean = np.mean(smoothed_motion)
    global_std = np.std(smoothed_motion)
    window_frames = int(local_window_seconds * fps)

    if window_frames >= 3 and window_frames < len(smoothed_motion):
        local_mean, local_std = local_mean_std(smoothed_motion, window_frames)
        local_std = np.maximum(local_std, LOCAL_STD_FLOOR * global_std)

        dynamic_threshold = local_mean + k_video_highlight * local_std

        # Score d'un moment : de combien il dépasse son voisinage (en écarts-types)
        prominence = (smoothed_motion - local_mean) / np.maximum(local_std, 1e-9)

        def moment_score(start, end):
            return float(np.mean(prominence[start:end]))

    else:
        # Seuil global, calculé sur toute la vidéo
        dynamic_threshold = global_mean + k_video_highlight * global_std

        def moment_score(start, end):
            return float(np.mean(smoothed_motion[start:end]))

    # Récupération des frames dont le score dépasse le seuil
    high_motion_frames = np.where(smoothed_motion > dynamic_threshold)[0]

    moments = []
    min_duration = int(fps * min_duration_seconds) # durée minimale d'un moment fort en frames

    if len(high_motion_frames) > 0:
        start = high_motion_frames[0]
        prev = start

        # Regroupe les frames consécutives en segments continus
        for frame in high_motion_frames[1:]:
            if frame - prev > 1:
                # Conserve uniquement les segments assez longs pour être considérés comme des moments forts
                if prev - start >= min_duration:
                    moments.append((start, prev, moment_score(start, prev)))
                start = frame
            prev = frame

        if prev - start >= min_duration:
            moments.append((start, prev, moment_score(start, prev)))

        # Trie les moments par score décroissant pour prioriser les plus pertinents
        moments = sorted(moments, key=lambda x: x[2], reverse=True)

    return moments, smoothed_motion, dynamic_threshold

# --------------------------------------------------
# PRÉPARATION DES EXTRAITS
# --------------------------------------------------

def snap_to_cut(position, scene_cuts, tolerance_frames):
    """
    Déplace une borne d'extrait sur la coupure de scène la plus proche
    si elle est à moins de tolerance_frames : le raccord tombe alors
    sur un changement de plan plutôt qu'au milieu d'une action.
    """
    if not scene_cuts or tolerance_frames <= 0:
        return position

    nearest = min(scene_cuts, key=lambda cut: abs(cut - position))

    if abs(nearest - position) <= tolerance_frames:
        return int(nearest)

    return position


def prepare_clip(
    start,
    end,
    fps,
    frame_count,
    padding_seconds=0.0,
    min_clip_seconds=0.0,
    scene_cuts=None,
    snap_tolerance_seconds=0.0,
):
    """
    Transforme un moment fort brut en extrait regardable :
    - marge avant et après le pic (on voit l'action arriver et finir) ;
    - durée minimale (évite les extraits saccadés de quelques images) ;
    - bornes calées sur les coupures de scène proches.
    """
    padding = int(round(padding_seconds * fps))
    start = start - padding
    end = end + padding

    # Allonger autour du centre si l'extrait est trop court
    min_frames = int(round(min_clip_seconds * fps))

    if end - start < min_frames:
        missing = min_frames - (end - start)
        start -= missing // 2
        end += missing - missing // 2

    # Rester dans la vidéo (en décalant plutôt qu'en raccourcissant)
    if start < 0:
        end = min(frame_count, end - start)
        start = 0

    if end > frame_count:
        start = max(0, start - (end - frame_count))
        end = frame_count

    tolerance = int(round(snap_tolerance_seconds * fps))
    snapped_start = snap_to_cut(start, scene_cuts, tolerance)
    snapped_end = snap_to_cut(end, scene_cuts, tolerance)

    # Ne garder le calage que s'il laisse un extrait assez long
    if snapped_end - snapped_start >= max(1, min_frames // 2):
        start, end = snapped_start, snapped_end

    return int(start), int(end)


def subtract_intervals(start, end, taken):
    """Renvoie les morceaux de [start, end) non couverts par `taken`."""
    pieces = [(start, end)]

    for taken_start, taken_end in taken:
        next_pieces = []

        for piece_start, piece_end in pieces:
            if taken_end <= piece_start or taken_start >= piece_end:
                next_pieces.append((piece_start, piece_end))
                continue

            if piece_start < taken_start:
                next_pieces.append((piece_start, taken_start))

            if taken_end < piece_end:
                next_pieces.append((taken_end, piece_end))

        pieces = next_pieces

    return pieces


# --------------------------------------------------
# SÉLECTION DU BEST OF
# --------------------------------------------------

def select_bestof_segments(
    moments,
    scene_segments,
    fps,
    frame_count,
    min_moments=5,
    merge_gap_seconds=1.0,
    min_bestof_duration=30.0,
    max_bestof_duration=60.0,
    score_signal=None,
    scene_cuts=None,
    padding_seconds=0.0,
    min_clip_seconds=0.0,
    snap_tolerance_seconds=0.0,
):
    """
    Choisit les extraits du Best Of entre min et max secondes :
    1. les moments forts, du meilleur score au moins bon (préparés par
       prepare_clip : marge, durée minimale, calage sur les coupures) ;
    2. si la durée minimale n'est pas atteinte, les scènes les plus
       intéressantes (meilleur score moyen d'abord, et non plus dans
       l'ordre chronologique) ;
    3. fusion des extraits proches, remise dans l'ordre chronologique.
    """
    video_duration = frame_count / fps

    # Adapter les durées demandées à la durée réelle de la vidéo
    min_duration = min(min_bestof_duration, video_duration)
    max_duration = min(max_bestof_duration, video_duration)

    if min_duration <= 0 or max_duration <= 0:
        raise ValueError("Les durées du Best Of doivent être positives.")

    if min_duration > max_duration:
        raise ValueError(
            "La durée minimale doit être inférieure ou égale "
            "à la durée maximale."
        )

    min_frames = int(min_duration * fps)
    max_frames = int(max_duration * fps)

    # Morceaux plus courts ignorés (ex. reste d'un chevauchement)
    min_piece_frames = max(1, int(0.3 * fps))

    selected_moments = []
    current_frames = 0

    def add_segment(start, end):
        """Ajoute la partie encore libre d'un extrait, sans dépasser le maximum."""
        nonlocal current_frames

        start = max(0, int(start))
        end = min(frame_count, int(end))

        for piece_start, piece_end in subtract_intervals(start, end, selected_moments):
            remaining_frames = max_frames - current_frames

            if remaining_frames <= 0:
                return

            piece_length = piece_end - piece_start
            length = min(piece_length, remaining_frames)

            # Un morceau intact est toujours gardé ; un reste trop court non
            if length > 0 and (length >= min_piece_frames or length == piece_length == end - start):
                selected_moments.append((piece_start, piece_start + length))
                current_frames += length

    # 1. Moments forts, du meilleur score au moins bon
    for start, end, _score in moments:
        if current_frames >= max_frames:
            break

        if (
            len(selected_moments) >= min_moments
            and current_frames >= min_frames
        ):
            break

        clip_start, clip_end = prepare_clip(
            start, end, fps, frame_count,
            padding_seconds=padding_seconds,
            min_clip_seconds=min_clip_seconds,
            scene_cuts=scene_cuts,
            snap_tolerance_seconds=snap_tolerance_seconds,
        )
        add_segment(clip_start, clip_end)

    # 2. Compléter avec les scènes les plus intéressantes
    if current_frames < min_frames:
        candidates = list(scene_segments)

        if score_signal is not None and len(score_signal) > 0:
            def scene_score(segment):
                piece = score_signal[segment[0]:segment[1]]
                return float(np.mean(piece)) if len(piece) else 0.0

            candidates.sort(key=scene_score, reverse=True)

        min_scene_frames = int(min_clip_seconds * fps)

        for start, end in candidates:
            if current_frames >= min_frames or current_frames >= max_frames:
                break

            if end - start < min_scene_frames:
                continue

            add_segment(start, end)

    # 3. Fusionner les segments proches, sans dépasser le maximum
    selected_moments.sort(key=lambda segment: segment[0])

    merge_gap_frames = int(merge_gap_seconds * fps)
    merged_segments = merge_close_segments(selected_moments, merge_gap_frames)

    # 4. Contrôler à nouveau la durée après la fusion
    final_segments = []
    remaining_frames = max_frames

    for start, end in merged_segments:
        if remaining_frames <= 0:
            break

        length = min(end - start, remaining_frames)

        if length > 0:
            final_segments.append((start, start + length))
            remaining_frames -= length

    selected_moments = final_segments

    current_duration = sum(
        end - start for start, end in selected_moments
    ) / fps

    print(
        f"Durée demandée : {min_duration:.1f} à "
        f"{max_duration:.1f} secondes"
    )

    if current_duration < min_duration:
        print(
            "⚠️ Impossible d'atteindre la durée minimale avec "
            "les segments disponibles."
        )

    return (
        selected_moments,
        video_duration,
        min_duration,
        current_duration,
    )
