"""
Évaluation de l'algorithme sur des vidéos annotées à la main.

Pour chaque vidéo, on compare les passages choisis par l'algorithme aux
moments forts annotés par un humain, pour chaque préréglage :

- précision : part du Best Of qui est vraiment un moment fort ;
- rappel    : part des moments forts annotés qui se retrouvent dans le Best Of ;
- F1        : moyenne harmonique des deux.

Annotations : un fichier CSV par vidéo, avec une ligne par moment fort,
en secondes :

    start,end
    12.5,18
    43,47.2

Utilisation (depuis le dossier video-assistant) :

    python -m app.evaluate data/samples/match.mp4 data/samples/match.csv
    python -m app.evaluate video1.mp4 video1.csv video2.mp4 video2.csv

Les signaux de chaque vidéo sont calculés une seule fois ; seuls la
détection et la sélection sont refaites pour chaque préréglage.
"""

import argparse
import csv
import sys
from pathlib import Path

from app.analyze_video import compute_signals, plan_bestof

# Mêmes valeurs que l'interface web et cli.py
PRESETS = {
    "sensible": {"k_audio": 0.4, "k_video_cut": 1.5, "k_video_highlight": 0.5},
    "equilibre": {"k_audio": 0.7, "k_video_cut": 2.0, "k_video_highlight": 0.7},
    "strict": {"k_audio": 1.2, "k_video_cut": 2.5, "k_video_highlight": 1.0},
}


def read_annotations(path):
    """Lit un CSV start,end (secondes) et renvoie une liste triée d'intervalles."""
    intervals = []

    with open(path, newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            start, end = float(row["start"]), float(row["end"])

            if end <= start:
                raise ValueError(f"Intervalle invalide dans {path} : {row}")

            intervals.append((start, end))

    return sorted(intervals)


def total_length(intervals):
    return sum(end - start for start, end in intervals)


def overlap_length(first, second):
    """Durée commune entre deux listes d'intervalles (chacune sans chevauchement)."""
    total = 0.0

    for start_a, end_a in first:
        for start_b, end_b in second:
            total += max(0.0, min(end_a, end_b) - max(start_a, start_b))

    return total


def merge(intervals):
    """Fusionne les intervalles qui se chevauchent."""
    merged = []

    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))

    return merged


def score(selected, annotated):
    """Précision, rappel et F1 (en durée) d'une sélection."""
    selected = merge(selected)
    annotated = merge(annotated)

    common = overlap_length(selected, annotated)
    selected_length = total_length(selected)
    annotated_length = total_length(annotated)

    precision = common / selected_length if selected_length else 0.0
    recall = common / annotated_length if annotated_length else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall
        else 0.0
    )

    return precision, recall, f1


# --------------------------------------------------
# CONFIGURATIONS COMPARÉES
# --------------------------------------------------

PRESET_LABELS = {"sensible": "Sensible", "equilibre": "Équilibré", "strict": "Strict"}

# Les préréglages utilisent les réglages par défaut de l'algorithme
# (LOCAL_WINDOW_SECONDS, ONSET_WEIGHT dans analyze_video.py).

# Variantes de l'algorithme (avec le préréglage équilibré) : chaque
# amélioration est mesurée séparément, puis combinée.
VARIANTS = {
    "v1 (seuil global, volume)": {"local_window_seconds": 0, "onset_weight": 0},
    "+ seuil local": {"local_window_seconds": 30, "onset_weight": 0},
    "+ attaques sonores": {"local_window_seconds": 0, "onset_weight": 0.5},
    "seuil local + attaques": {"local_window_seconds": 30, "onset_weight": 0.5},
}


def configurations():
    """Préréglages (algorithme actuel), puis variantes de l'algorithme."""
    configs = {
        f"préréglage {PRESET_LABELS[name]}": settings
        for name, settings in PRESETS.items()
    }

    for name, options in VARIANTS.items():
        configs[name] = {**PRESETS["equilibre"], **options}

    return configs


def evaluate_video(video_path, annotations, min_duration, max_duration):
    """Renvoie une ligne de résultats par configuration."""
    signals = compute_signals(str(video_path))
    fps = signals["fps"]
    rows = []

    for config, settings in configurations().items():
        plan = plan_bestof(
            signals,
            min_bestof_duration=min_duration,
            max_bestof_duration=max_duration,
            verbose=False,
            **settings,
        )

        selected = [(start / fps, end / fps) for start, end in plan["selected"]]
        precision, recall, f1 = score(selected, annotations)

        rows.append({
            "video": Path(video_path).name,
            "config": config,
            "bestof_seconds": round(total_length(selected), 1),
            "precision": round(precision, 3),
            "recall": round(recall, 3),
            "f1": round(f1, 3),
        })

    return rows


def average_rows(rows):
    """Moyenne de chaque configuration sur toutes les vidéos."""
    averages = []

    for config in configurations():
        config_rows = [row for row in rows if row["config"] == config]
        count = len(config_rows)

        averages.append({
            "video": "MOYENNE",
            "config": config,
            "bestof_seconds": round(sum(r["bestof_seconds"] for r in config_rows) / count, 1),
            **{
                key: round(sum(r[key] for r in config_rows) / count, 3)
                for key in ("precision", "recall", "f1")
            },
        })

    return averages


# --------------------------------------------------
# GRAPHIQUE POUR LE RAPPORT
# --------------------------------------------------

# Palette catégorielle validée (daltonisme) ; motifs pour l'impression N&B
METRICS = [
    ("precision", "Précision", "#257de0", ""),
    ("recall", "Rappel", "#f47230", "//"),
    ("f1", "F1", "#00b894", "\\\\"),
]


def save_chart(averages, path, video_count):
    """Barres groupées précision / rappel / F1 par configuration."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np

    labels = [row["config"] for row in averages]
    x = np.arange(len(labels))
    width = 0.26

    fig, ax = plt.subplots(figsize=(11, 5.2))

    for index, (key, name, color, hatch) in enumerate(METRICS):
        values = [row[key] for row in averages]
        bars = ax.bar(
            x + (index - 1) * width, values, width,
            label=name, color=color, hatch=hatch,
            edgecolor="white", linewidth=2,   # espace entre barres voisines
        )

        # Valeur affichée seulement pour F1 (la mesure de synthèse)
        if key == "f1":
            ax.bar_label(bars, fmt="%.2f", padding=3, fontsize=9, color="#333333")

    # Séparer visuellement préréglages et variantes
    split = len(PRESETS) - 0.5
    ax.axvline(split, color="#bbbbbb", linewidth=1)

    ax.set_xticks(x, labels, rotation=18, ha="right")
    ax.set_ylim(0, 1.08)
    ax.set_ylabel("Score (0 à 1)")
    ax.set_title(
        f"Qualité du Best Of face aux annotations ({video_count} vidéo"
        f"{'s' if video_count > 1 else ''})",
        loc="left", fontweight="bold",
    )

    ax.grid(axis="y", color="#e6e6e6", linewidth=0.8)
    ax.set_axisbelow(True)

    for side in ("top", "right"):
        ax.spines[side].set_visible(False)

    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.32), ncol=3, frameon=False)

    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


# --------------------------------------------------
# PROGRAMME PRINCIPAL
# --------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Évalue les préréglages et variantes sur des vidéos annotées.",
    )
    parser.add_argument(
        "pairs",
        nargs="+",
        help="vidéo puis CSV d'annotations, éventuellement plusieurs fois",
    )
    parser.add_argument("--min", type=float, default=30, help="durée minimale (s)")
    parser.add_argument("--max", type=float, default=60, help="durée maximale (s)")
    parser.add_argument(
        "--output",
        default="outputs/evaluation.csv",
        help="fichier CSV des résultats (le graphique est enregistré à côté)",
    )
    args = parser.parse_args(argv)

    if len(args.pairs) % 2:
        parser.error("Donne les fichiers par paires : vidéo puis annotations.")

    rows = []
    pairs = list(zip(args.pairs[::2], args.pairs[1::2], strict=True))

    for video, annotation in pairs:
        print(f"\n▶️ {video}", file=sys.stderr)
        rows += evaluate_video(video, read_annotations(annotation), args.min, args.max)

    averages = average_rows(rows)
    rows += averages

    # Tableau lisible dans le terminal
    header = (
        f"{'vidéo':<22}{'configuration':<28}{'durée (s)':>10}"
        f"{'précision':>11}{'rappel':>9}{'F1':>8}"
    )
    print("\n" + header)
    print("-" * len(header))

    for row in rows:
        print(
            f"{row['video'][:21]:<22}{row['config'][:27]:<28}"
            f"{row['bestof_seconds']:>10}{row['precision']:>11.3f}"
            f"{row['recall']:>9.3f}{row['f1']:>8.3f}"
        )

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)

    with open(output, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    chart = output.with_suffix(".png")
    save_chart(averages, chart, len(pairs))

    print(f"\n📄 Résultats enregistrés : {output}")
    print(f"📊 Graphique enregistré : {chart}")


if __name__ == "__main__":
    main()
