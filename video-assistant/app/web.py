import hmac
import json
import logging
import os
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from flask import (
    Flask,
    Response,
    jsonify,
    render_template,
    request,
    send_file,
    url_for,
)
from werkzeug.utils import secure_filename

from app.analyze_video import PLAN_FILENAME, analyze_video
from app.export import OUTPUT_FORMATS, export_best_of
from app.video_analysis import read_video_metadata

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

app = Flask(__name__)

# Logs visibles dans la console locale et dans les logs Render.
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s %(message)s",
)
app.logger.setLevel(logging.INFO)

APP_DIR = Path(__file__).resolve().parent
PROJECT_DIR = APP_DIR.parent

UPLOAD_DIR = APP_DIR / "uploads"
OUTPUT_DIR = PROJECT_DIR / "outputs"

ALLOWED_EXTENSIONS = {"mp4", "mov", "avi", "mkv", "webm"}
MAX_UPLOAD_SIZE = 500 * 1024 * 1024

# Durée maximale acceptée pour une vidéo source (0 = pas de limite).
MAX_VIDEO_DURATION = float(os.environ.get("MAX_VIDEO_DURATION_SECONDS", "600"))

# Mot de passe facultatif : s'il est défini, tout le site le demande.
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")

# Durée de conservation des Best Of générés (le disque Render est limité).
JOB_RETENTION_SECONDS = int(os.environ.get("JOB_RETENTION_HOURS", "6")) * 3600

# Fichiers d'analyse affichables dans l'interface (nom → titre).
ARTIFACTS = {
    "thumbnail.png": "Miniature",
    "combined_plot.png": "Score fusionné audio + vidéo",
    "motion_plot.png": "Mouvement et coupures de scène",
    "audio_plot.png": "Score audio (volume + attaques sonores)",
}

app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_SIZE

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# Une seule analyse à la fois pour limiter la consommation mémoire.
executor = ThreadPoolExecutor(max_workers=1)

# L'état des tâches est enregistré sur disque (un fichier JSON par tâche) :
# il reste lisible si le serveur redémarre ou si plusieurs processus
# gunicorn répondent aux requêtes.
jobs_lock = threading.Lock()


class JobCancelled(Exception):
    """Levée dans le traitement quand l'utilisateur annule la tâche."""


# --------------------------------------------------
# OUTILS
# --------------------------------------------------

def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


def valid_job_id(job_id):
    return job_id.isalnum() and len(job_id) <= 64


def jobs_dir():
    path = OUTPUT_DIR / "jobs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def job_path(job_id):
    return jobs_dir() / f"{job_id}.json"


def read_job(job_id):
    try:
        with open(job_path(job_id), encoding="utf-8") as file:
            return json.load(file)
    except (OSError, ValueError):
        return None


def write_job(job_id, data):
    """Écrit l'état d'une tâche de façon atomique."""
    path = job_path(job_id)
    temp_path = path.with_suffix(".tmp")

    with open(temp_path, "w", encoding="utf-8") as file:
        json.dump(data, file)

    os.replace(temp_path, path)


def update_job(job_id, **values):
    """Met à jour les informations d'une tâche de manière sécurisée."""
    with jobs_lock:
        job = read_job(job_id)

        if job is None:
            return None

        job.update(values)
        job["updated_at"] = time.time()
        write_job(job_id, job)
        return job


def active_jobs():
    """Tâches en attente ou en cours, de la plus ancienne à la plus récente."""
    jobs = []

    for path in jobs_dir().glob("*.json"):
        job = read_job(path.stem)

        if job and job.get("status") in {"queued", "processing"}:
            jobs.append((job.get("created_at", 0), path.stem))

    return [job_id for _, job_id in sorted(jobs)]


def mark_interrupted_jobs():
    """
    Au démarrage, une tâche encore « en cours » signifie que le processus
    précédent a été arrêté pendant le traitement (le plus souvent par
    manque de mémoire sur l'hébergeur).
    """
    for path in jobs_dir().glob("*.json"):
        job = read_job(path.stem)

        if job and job.get("status") in {"queued", "processing"}:
            job.update(
                status="failed",
                message=(
                    "Le serveur a redémarré pendant la génération "
                    "(probablement par manque de mémoire). "
                    "Essaie avec une vidéo plus courte ou plus légère."
                ),
            )
            write_job(path.stem, job)


def cleanup_old_files():
    """Supprime les vidéos et résultats plus anciens que la rétention."""
    limit = time.time() - JOB_RETENTION_SECONDS

    for folder in (UPLOAD_DIR, OUTPUT_DIR, jobs_dir()):
        for path in folder.iterdir():
            try:
                if path.name == "jobs" or path.stat().st_mtime > limit:
                    continue

                if path.is_dir():
                    shutil.rmtree(path, ignore_errors=True)
                else:
                    path.unlink()

            except OSError:
                pass


def remove_file(path):
    try:
        if path.exists():
            path.unlink()
    except OSError:
        app.logger.warning("Impossible de supprimer le fichier : %s", path)


mark_interrupted_jobs()


# --------------------------------------------------
# MOT DE PASSE FACULTATIF
# --------------------------------------------------

@app.before_request
def require_password():
    """
    Si APP_PASSWORD est défini, le navigateur demande un identifiant
    (n'importe lequel) et ce mot de passe avant d'ouvrir le site.
    """
    if not APP_PASSWORD:
        return None

    auth = request.authorization
    password = (auth.password or "") if auth else ""

    if hmac.compare_digest(password.encode(), APP_PASSWORD.encode()):
        return None

    return Response(
        "Mot de passe requis.",
        401,
        {"WWW-Authenticate": 'Basic realm="FRAME"'},
    )


# --------------------------------------------------
# DONNÉES POUR LES TEMPLATES
# --------------------------------------------------

@app.context_processor
def inject_template_helpers():
    """
    static_url() ajoute la date de modification du fichier à son adresse
    (?v=...) : après chaque déploiement l'adresse change, donc le navigateur
    recharge le CSS/JS au lieu de garder l'ancienne version en cache.
    """
    def static_url(filename):
        try:
            version = int((APP_DIR / "static" / filename).stat().st_mtime)
        except OSError:
            version = 0

        return url_for("static", filename=filename, v=version)

    return {
        "static_url": static_url,
        "max_video_duration": int(MAX_VIDEO_DURATION),
    }


# --------------------------------------------------
# TRAITEMENT VIDÉO EN ARRIÈRE-PLAN
# --------------------------------------------------

def process_video(job_id, input_path, settings):
    """Exécute l'algorithme vidéo dans un thread séparé."""

    artifacts_dir = OUTPUT_DIR / job_id
    output_path = OUTPUT_DIR / f"{job_id}.mp4"
    succeeded = False

    try:
        job = read_job(job_id)

        if job is None or job.get("cancel_requested"):
            raise JobCancelled()

        update_job(
            job_id,
            status="processing",
            message="Analyse du mouvement et du son...",
            started_at=time.time(),
        )

        def on_progress(message=None, percent=None):
            values = {}

            if message is not None:
                values["message"] = message

            if percent is not None:
                values["progress"] = percent

            job = update_job(job_id, **values) if values else read_job(job_id)

            # Interrompt le traitement dès que l'annulation est demandée.
            # Les sous-processus ffmpeg sont arrêtés par les blocs finally.
            if job is None or job.get("cancel_requested"):
                raise JobCancelled()

        app.logger.info("[%s] Début de l'analyse vidéo", job_id)

        result = analyze_video(
            str(input_path),
            k_audio=settings["k_audio"],
            k_video_cut=settings["k_video_cut"],
            k_video_highlight=settings["k_video_highlight"],
            audio_weight=settings["audio_weight"],
            video_weight=settings["video_weight"],
            max_scene_duration=settings["max_scene_duration"],
            output_name=f"{job_id}.mp4",
            artifacts_dir=artifacts_dir,
            min_bestof_duration=settings["min_bestof_duration"],
            max_bestof_duration=settings["max_bestof_duration"],
            progress_callback=on_progress,
            output_format=settings.get("output_format", "original"),
        )

        # Récupérer le chemin retourné par l'algorithme.
        if result:
            result_path = Path(result)

            if result_path.is_file():
                output_path = result_path

        # Vérifier que la vidéo a réellement été créée.
        if not output_path.is_file():
            raise FileNotFoundError(
                "L'algorithme n'a pas produit le fichier Best Of attendu."
            )

        # Graphiques et miniature effectivement produits.
        # Les URL sont construites à la main : url_for() n'est pas
        # utilisable depuis ce thread d'arrière-plan.
        artifacts = [
            {
                "title": title,
                "url": f"/api/artifact/{job_id}/{name}",
            }
            for name, title in ARTIFACTS.items()
            if (artifacts_dir / name).is_file()
        ]

        update_job(
            job_id,
            status="completed",
            message="Ton Best Of est prêt !",
            progress=100,
            artifacts=artifacts,
            plan=read_plan(artifacts_dir),
            output_format=settings.get("output_format", "original"),
            **result_urls(job_id),
        )

        succeeded = True
        app.logger.info("[%s] Best Of créé : %s", job_id, output_path)

    except JobCancelled:
        app.logger.info("[%s] Génération annulée", job_id)

        update_job(
            job_id,
            status="cancelled",
            message="Génération annulée.",
        )

        remove_file(output_path)
        shutil.rmtree(artifacts_dir, ignore_errors=True)

    except Exception as error:
        app.logger.exception("[%s] Échec de la génération", job_id)

        update_job(
            job_id,
            status="failed",
            message=f"La génération a échoué : {error}",
            error=repr(error),
        )

    finally:
        # La vidéo source est gardée après un succès (pour refaire le
        # montage à la main) et supprimée avec le reste à la fin de la
        # durée de conservation. Sinon, elle est supprimée tout de suite.
        if not succeeded:
            remove_file(input_path)


def result_urls(job_id):
    """Liens du résultat ; ?v= force le navigateur à recharger après un remontage."""
    version = int(time.time())

    return {
        "preview_url": f"/api/preview/{job_id}?v={version}",
        "download_url": f"/api/download/{job_id}?v={version}",
    }


def read_plan(artifacts_dir):
    try:
        with open(artifacts_dir / PLAN_FILENAME, encoding="utf-8") as file:
            return json.load(file)
    except (OSError, ValueError):
        return None


def source_path(job_id):
    """Vidéo source gardée pour une tâche (ou None si elle a expiré)."""
    matches = list(UPLOAD_DIR.glob(f"{job_id}.*"))
    return matches[0] if matches else None


def process_reexport(job_id, segments, output_format, candidates=None):
    """Refait uniquement le montage avec les extraits choisis à la main."""
    try:
        source = source_path(job_id)

        if source is None:
            raise FileNotFoundError("La vidéo source a expiré.")

        job = read_job(job_id) or {}
        has_audio = (job.get("plan") or {}).get("has_audio", True)

        update_job(
            job_id,
            status="processing",
            message="Nouveau montage avec ta sélection...",
            progress=0,
        )

        def on_progress(fraction):
            job = update_job(job_id, progress=round(99 * min(max(fraction, 0), 1)))

            if job is None or job.get("cancel_requested"):
                raise JobCancelled()

        # Les extraits sont en secondes : fps=1 les passe tels quels.
        export_best_of(
            source,
            segments,
            output_name=f"{job_id}.mp4",
            fps=1.0,
            has_audio=has_audio,
            progress_callback=on_progress,
            output_format=output_format,
        )

        # Mémoriser la sélection dans le plan affiché par l'interface
        plan = job.get("plan") or {}

        if candidates is not None:
            plan["candidates"] = candidates

        for candidate in plan.get("candidates", []):
            candidate["selected"] = any(
                abs(candidate["start"] - start) < 1e-3
                and abs(candidate["end"] - end) < 1e-3
                for start, end in segments
            )

        update_job(
            job_id,
            status="completed",
            message="Nouveau montage prêt !",
            progress=100,
            plan=plan,
            output_format=output_format,
            **result_urls(job_id),
        )

    except JobCancelled:
        update_job(
            job_id,
            status="cancelled",
            message="Nouveau montage annulé.",
            cancel_requested=False,
        )

    except Exception as error:
        app.logger.exception("[%s] Échec du remontage", job_id)

        update_job(
            job_id,
            status="failed",
            message=f"Le nouveau montage a échoué : {error}",
            error=repr(error),
        )


# --------------------------------------------------
# PAGE PRINCIPALE
# --------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/healthz")
def healthz():
    """Réponse légère : contrôle de santé Render et réveil du serveur avant une démo."""
    return jsonify({"status": "ok", "active_jobs": len(active_jobs())}), 200


@app.route("/favicon.ico")
def favicon():
    return send_file(APP_DIR / "static" / "favicon.svg", mimetype="image/svg+xml")


# --------------------------------------------------
# DÉMARRER UNE GÉNÉRATION
# --------------------------------------------------

def read_settings(form):
    """Lit et valide les réglages. Renvoie (réglages, message d'erreur)."""
    try:
        settings = {
            "k_audio": float(form.get("k_audio", 0.7)),
            "k_video_cut": float(form.get("k_video_cut", 2.0)),
            "k_video_highlight": float(form.get("k_video_highlight", 0.7)),
            "audio_weight": float(form.get("audio_weight", 0.3)),
            "video_weight": float(form.get("video_weight", 0.7)),
            "max_scene_duration": float(form.get("max_scene_duration", 3.0)),
            "min_bestof_duration": float(form.get("min_bestof_duration", 30)),
            "max_bestof_duration": float(form.get("max_bestof_duration", 60)),
        }
    except (ValueError, TypeError):
        return None, "Un ou plusieurs réglages sont invalides."

    if not 0 <= settings["k_audio"] <= 2:
        return None, "Le seuil audio doit être entre 0 et 2."

    if not 0.5 <= settings["k_video_cut"] <= 4:
        return None, "Le seuil de coupure doit être entre 0,5 et 4."

    if not 0 <= settings["k_video_highlight"] <= 2:
        return None, "Le seuil des moments forts doit être entre 0 et 2."

    if not (
        0 <= settings["audio_weight"] <= 1
        and 0 <= settings["video_weight"] <= 1
    ):
        return None, "Les poids audio et vidéo doivent être entre 0 et 1."

    if settings["audio_weight"] + settings["video_weight"] <= 0:
        return None, "Au moins un des deux poids doit être positif."

    if not 1 <= settings["max_scene_duration"] <= 10:
        return None, (
            "La durée maximale des scènes doit être entre 1 et 10 secondes."
        )

    if not 0 < settings["min_bestof_duration"] <= 600:
        return None, "La durée minimale doit être comprise entre 0 et 600 s."

    if not 0 < settings["max_bestof_duration"] <= 600:
        return None, "La durée maximale doit être comprise entre 0 et 600 s."

    if settings["max_bestof_duration"] < settings["min_bestof_duration"]:
        return None, (
            "La durée maximale doit être supérieure "
            "ou égale à la durée minimale."
        )

    settings["output_format"] = form.get("output_format", "original")

    if settings["output_format"] not in OUTPUT_FORMATS:
        return None, "Format de sortie inconnu."

    return settings, None


@app.route("/api/generate", methods=["POST"])
def generate_best_of():
    app.logger.info("Requête de génération reçue")

    # Vérifier la présence de la vidéo.
    if "video" not in request.files:
        return jsonify({"error": "Aucune vidéo n'a été envoyée."}), 400

    video = request.files["video"]

    if not video.filename:
        return jsonify({"error": "Veuillez sélectionner une vidéo."}), 400

    if not allowed_file(video.filename):
        return jsonify({
            "error": "Format non accepté. Utilisez MP4, MOV, AVI, MKV ou WEBM."
        }), 400

    settings, error = read_settings(request.form)

    if error:
        return jsonify({"error": error}), 400

    # Libérer de la place sur le disque avant une nouvelle génération.
    cleanup_old_files()

    job_id = uuid.uuid4().hex

    original_name = secure_filename(video.filename)
    extension = Path(original_name).suffix.lower()

    input_path = UPLOAD_DIR / f"{job_id}{extension}"

    try:
        video.save(str(input_path))
        app.logger.info("[%s] Vidéo reçue : %s", job_id, original_name)

        # Refuser les vidéos trop longues (protège le serveur partagé).
        if MAX_VIDEO_DURATION > 0:
            fps, frame_count = read_video_metadata(input_path)

            if fps and frame_count / fps > MAX_VIDEO_DURATION:
                remove_file(input_path)
                return jsonify({
                    "error": (
                        "La vidéo dépasse la durée maximale autorisée "
                        f"({int(MAX_VIDEO_DURATION // 60)} min)."
                    )
                }), 400

        with jobs_lock:
            write_job(job_id, {
                "status": "queued",
                "message": "Vidéo reçue. En attente de l'analyse...",
                "progress": 0,
                "created_at": time.time(),
                "updated_at": time.time(),
            })

        executor.submit(process_video, job_id, input_path, settings)

        app.logger.info("[%s] Tâche envoyée au traitement", job_id)

        return jsonify({
            "success": True,
            "job_id": job_id,
            "status_url": url_for("job_status", job_id=job_id),
            "cancel_url": url_for("cancel_job", job_id=job_id),
            "message": "La génération a démarré.",
        }), 202

    except Exception:
        app.logger.exception("Impossible de démarrer la génération")

        remove_file(input_path)
        remove_file(job_path(job_id))

        return jsonify({
            "error": "Impossible de démarrer la génération."
        }), 500


# --------------------------------------------------
# SUIVRE L'AVANCEMENT
# --------------------------------------------------

@app.route("/api/status/<job_id>", methods=["GET"])
def job_status(job_id):

    if not valid_job_id(job_id):
        return jsonify({"error": "Identifiant invalide."}), 400

    job = read_job(job_id)

    if job is None:
        return jsonify({
            "status": "unknown",
            "message": "Tâche introuvable. Le serveur a peut-être redémarré.",
        }), 404

    # Position dans la file d'attente (nombre de vidéos avant celle-ci).
    if job.get("status") == "queued":
        queue = active_jobs()

        if job_id in queue:
            ahead = queue.index(job_id)
            job["queue_position"] = ahead

            if ahead > 0:
                job["message"] = (
                    f"En attente : {ahead} vidéo"
                    f"{'s' if ahead > 1 else ''} avant la tienne."
                )

    return jsonify(job), 200


# --------------------------------------------------
# ANNULER
# --------------------------------------------------

@app.route("/api/cancel/<job_id>", methods=["POST"])
def cancel_job(job_id):

    if not valid_job_id(job_id):
        return jsonify({"error": "Identifiant invalide."}), 400

    job = update_job(job_id, cancel_requested=True)

    if job is None:
        return jsonify({"error": "Tâche introuvable."}), 404

    if job.get("status") in {"completed", "failed", "cancelled"}:
        return jsonify({"status": job["status"]}), 200

    app.logger.info("[%s] Annulation demandée", job_id)

    return jsonify({"status": "cancelling"}), 202


# --------------------------------------------------
# REFAIRE LE MONTAGE AVEC UNE SÉLECTION MANUELLE
# --------------------------------------------------

MAX_REEXPORT_SEGMENTS = 200


def read_candidates(raw, duration):
    """Valide la liste d'extraits envoyée par l'éditeur (ou None si absente/invalide)."""
    if not isinstance(raw, list) or not raw or len(raw) > MAX_REEXPORT_SEGMENTS:
        return None

    candidates = []

    try:
        for item in raw:
            start, end = float(item["start"]), float(item["end"])

            if not 0 <= start < end <= duration + 0.5:
                return None

            candidates.append({
                "start": round(start, 3),
                "end": round(end, 3),
                "selected": bool(item.get("selected")),
                "score": float(item.get("score", 0)),
            })

    except (TypeError, ValueError, KeyError):
        return None

    return sorted(candidates, key=lambda candidate: candidate["start"])


@app.route("/api/reexport/<job_id>", methods=["POST"])
def reexport_job(job_id):

    if not valid_job_id(job_id):
        return jsonify({"error": "Identifiant invalide."}), 400

    job = read_job(job_id)

    if job is None:
        return jsonify({"error": "Tâche introuvable."}), 404

    if job.get("status") != "completed":
        return jsonify({
            "error": "Le Best Of doit être terminé avant de refaire le montage."
        }), 409

    if source_path(job_id) is None:
        return jsonify({
            "error": "La vidéo source a expiré : relance une génération."
        }), 410

    data = request.get_json(silent=True) or {}
    duration = (job.get("plan") or {}).get("video_duration", 0)

    # Valider les extraits : nombres, dans la vidéo, triés, sans chevauchement
    try:
        segments = sorted(
            (float(start), float(end))
            for start, end in data.get("segments", [])
        )
    except (TypeError, ValueError):
        return jsonify({"error": "Extraits invalides."}), 400

    if not segments or len(segments) > MAX_REEXPORT_SEGMENTS:
        return jsonify({"error": "Choisis au moins un extrait."}), 400

    for index, (start, end) in enumerate(segments):
        if not (0 <= start < end <= duration + 0.5):
            return jsonify({"error": "Extrait hors de la vidéo."}), 400

        if index and start < segments[index - 1][1]:
            return jsonify({"error": "Des extraits se chevauchent."}), 400

    output_format = data.get("output_format", job.get("output_format", "original"))

    if output_format not in OUTPUT_FORMATS:
        return jsonify({"error": "Format de sortie inconnu."}), 400

    # Extraits affichés dans l'éditeur, avec leurs bornes éventuellement
    # ajustées : mémorisés pour retrouver la frise telle que laissée.
    candidates = read_candidates(data.get("candidates"), duration)

    update_job(
        job_id,
        status="queued",
        message="Nouveau montage en attente...",
        progress=0,
        cancel_requested=False,
    )

    executor.submit(process_reexport, job_id, segments, output_format, candidates)

    return jsonify({
        "success": True,
        "status_url": url_for("job_status", job_id=job_id),
        "cancel_url": url_for("cancel_job", job_id=job_id),
    }), 202


# --------------------------------------------------
# PRÉVISUALISATION, TÉLÉCHARGEMENT ET GRAPHIQUES
# --------------------------------------------------

@app.route("/api/preview/<job_id>", methods=["GET"])
def preview_video(job_id):

    if not valid_job_id(job_id):
        return jsonify({"error": "Identifiant invalide."}), 400

    video_path = OUTPUT_DIR / f"{job_id}.mp4"

    if not video_path.is_file():
        return jsonify({"error": "Vidéo introuvable."}), 404

    return send_file(video_path, mimetype="video/mp4", conditional=True)


@app.route("/api/download/<job_id>", methods=["GET"])
def download_video(job_id):

    if not valid_job_id(job_id):
        return jsonify({"error": "Identifiant invalide."}), 400

    video_path = OUTPUT_DIR / f"{job_id}.mp4"

    if not video_path.is_file():
        return jsonify({"error": "Vidéo introuvable."}), 404

    return send_file(
        video_path,
        mimetype="video/mp4",
        as_attachment=True,
        download_name="best_of.mp4",
        conditional=True,
    )


@app.route("/api/source/<job_id>", methods=["GET"])
def source_video(job_id):
    """Vidéo d'origine, pour revoir un extrait dans l'éditeur."""

    if not valid_job_id(job_id):
        return jsonify({"error": "Identifiant invalide."}), 400

    path = source_path(job_id)

    if path is None:
        return jsonify({"error": "La vidéo source a expiré."}), 404

    return send_file(path, conditional=True)


@app.route("/api/artifact/<job_id>/<name>", methods=["GET"])
def job_artifact(job_id, name):

    # Seuls les fichiers connus sont servis (pas de chemin arbitraire).
    if not valid_job_id(job_id) or name not in ARTIFACTS:
        return jsonify({"error": "Fichier invalide."}), 400

    path = OUTPUT_DIR / job_id / name

    if not path.is_file():
        return jsonify({"error": "Fichier introuvable."}), 404

    return send_file(path, mimetype="image/png")


# --------------------------------------------------
# GESTION DES ERREURS
# --------------------------------------------------

@app.errorhandler(413)
def file_too_large(error):
    return jsonify({
        "error": "La vidéo dépasse la limite autorisée de 500 Mo."
    }), 413


# --------------------------------------------------
# LANCEMENT LOCAL
# --------------------------------------------------

if __name__ == "__main__":
    app.run(
        debug=os.environ.get("FLASK_DEBUG") == "1",
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
    )
