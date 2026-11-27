from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

# Couleurs de l'interface web (voir static/style.css)
BACKGROUND = "#111111"
GRID = "#292929"
TEXT = "#f5f3ef"
MUTED = "#888780"
ORANGE = "#ff6b2c"
LIME = "#c7ff4a"
BLUE = "#5ab0ff"

STYLE = {
    "figure.facecolor": BACKGROUND,
    "axes.facecolor": BACKGROUND,
    "axes.edgecolor": GRID,
    "axes.labelcolor": MUTED,
    "axes.titlecolor": TEXT,
    "axes.titleweight": "bold",
    "axes.titlelocation": "left",
    "axes.grid": True,
    "grid.color": GRID,
    "grid.linewidth": 0.6,
    "xtick.color": MUTED,
    "ytick.color": MUTED,
    "legend.facecolor": BACKGROUND,
    "legend.edgecolor": GRID,
    "legend.labelcolor": TEXT,
    "font.size": 10,
}


def _time_axis(length, fps):
    """Abscisses en secondes (ou en frames si le FPS est inconnu)."""
    if fps:
        return np.arange(length) / fps, "Temps (s)"

    return np.arange(length), "Frame"


def _vertical_lines(ax, positions, fps, color, alpha):
    """Une seule collection de lignes (bien plus léger qu'un axvline par ligne)."""
    if len(positions) == 0:
        return

    x = np.asarray(positions, dtype=float)

    if fps:
        x = x / fps

    ax.vlines(
        x, 0, 1,
        transform=ax.get_xaxis_transform(),
        colors=color, linestyles=":", linewidth=0.8, alpha=alpha,
    )


def _legend(ax):
    """Légende sous le graphique, pour ne jamais masquer la courbe."""
    ax.legend(
        loc="upper center",
        bbox_to_anchor=(0.5, -0.16),
        ncol=3,
        frameon=False,
    )


def _save(fig, path, message):
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)
    print(f"{message} : {path}")


# Sauvegarde un graphique du signal de mouvement avec seuil et coupures détectées
def save_motion_plot(output_dir, motion_norm, video_cut_threshold, scene_cuts, fps=None):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    plot_path = output_dir / "motion_plot.png"

    x, x_label = _time_axis(len(motion_norm), fps)

    with plt.rc_context(STYLE):
        fig, ax = plt.subplots(figsize=(12, 4.5))
        ax.plot(x, motion_norm, color=BLUE, linewidth=0.9, label="Mouvement (normalisé)")
        ax.axhline(video_cut_threshold, color=ORANGE, linestyle="--", label="Seuil de coupure")
        _vertical_lines(ax, scene_cuts, fps, LIME, 0.7)

        ax.set_title("Analyse du mouvement et coupures de scène")
        ax.set_xlabel(x_label)
        ax.set_ylabel("Score de mouvement")
        _legend(ax)
        _save(fig, plot_path, "📈 Graphe sauvegardé")


# Sauvegarde un graphique du signal audio avec seuil et pics détectés
def save_audio_plot(base_path, audio_norm, audio_threshold, audio_peaks, fps=None):
    if len(audio_norm) == 0:
        print("ℹ️ Aucun signal audio : graphique audio ignoré.")
        return

    base_path = Path(base_path)
    base_path.mkdir(parents=True, exist_ok=True)
    audio_plot_path = base_path / "audio_plot.png"

    x, x_label = _time_axis(len(audio_norm), fps)

    with plt.rc_context(STYLE):
        fig, ax = plt.subplots(figsize=(12, 4.5))
        ax.plot(x, audio_norm, color=BLUE, linewidth=0.9, label="Score audio")
        ax.axhline(audio_threshold, color=ORANGE, linestyle="--", label="Seuil audio")

        # Zone au-dessus du seuil (plus lisible que des milliers de lignes)
        ax.fill_between(
            x, audio_threshold, audio_norm,
            where=audio_norm > audio_threshold,
            color=ORANGE, alpha=0.25, linewidth=0,
            label="Pics audio",
        )

        ax.set_title("Analyse audio : volume + attaques sonores")
        ax.set_xlabel(x_label)
        ax.set_ylabel("Score audio (normalisé)")
        _legend(ax)
        _save(fig, audio_plot_path, "🔊 Graphe audio sauvegardé")


# Sauvegarde un graphique du score fusionné (audio + vidéo) avec seuil
def save_combined_plot(
    base_path,
    smoothed_motion,
    fusion_highlight_threshold,
    fps=None,
    selected_segments=None,
):
    base_path = Path(base_path)
    base_path.mkdir(parents=True, exist_ok=True)
    combined_plot_path = base_path / "combined_plot.png"

    x, x_label = _time_axis(len(smoothed_motion), fps)

    with plt.rc_context(STYLE):
        fig, ax = plt.subplots(figsize=(12, 4.5))

        # Passages retenus dans le Best Of
        for index, (start, end) in enumerate(selected_segments or []):
            if fps:
                start, end = start / fps, end / fps

            ax.axvspan(
                start, end,
                color=LIME, alpha=0.18, linewidth=0,
                label="Retenu dans le Best Of" if index == 0 else None,
            )

        ax.plot(x, smoothed_motion, color=BLUE, linewidth=1.1, label="Score fusionné lissé")

        # Seuil global (une valeur) ou local (une valeur par image)
        if np.ndim(fusion_highlight_threshold) == 0:
            ax.axhline(
                fusion_highlight_threshold,
                color=ORANGE, linestyle="--",
                label="Seuil des moments forts",
            )
        else:
            ax.plot(
                x, fusion_highlight_threshold[: len(x)],
                color=ORANGE, linestyle="--", linewidth=1.1,
                label="Seuil local des moments forts",
            )

        ax.set_title("Score fusionné audio + vidéo et passages retenus")
        ax.set_xlabel(x_label)
        ax.set_ylabel("Score fusionné")
        _legend(ax)
        _save(fig, combined_plot_path, "🧠 Graphe fusionné sauvegardé")
