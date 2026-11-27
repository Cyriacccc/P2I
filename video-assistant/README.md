# Video Assistant — Génération automatique de Best Of vidéo

Video Assistant est un projet Python qui analyse une vidéo afin d'identifier des moments intéressants et de générer automatiquement un Best Of. Le projet comprend une interface Web développée avec Flask.

## Fonctionnalités

- Importation de vidéos depuis une interface Web.
- Analyse des mouvements et détection de scènes.
- Analyse audio et fusion des indicateurs pour sélectionner des moments.
- Génération automatique d'une vidéo Best Of.
- Préréglages Sensible / Équilibré / Strict, réglages avancés repliables.
- Jauge de progression avec estimation du temps restant, annulation possible.
- Prévisualisation et téléchargement du résultat.
- Graphiques d'analyse (passages retenus surlignés) et miniature affichés sous le résultat.
- Choix manuel des extraits sur une frise (aperçu, bornes réglables à la souris),
  puis nouveau montage sans relancer l'analyse.
- Formats de sortie : original, vertical 9:16 (TikTok, Reels) ou carré 1:1.
- Historique des derniers Best Of (gardé dans le navigateur).

## Fonctionnement de l'algorithme

1. **Signaux** (`compute_signals`) : un score de mouvement (différence entre
   images + variation d'histogramme) et un score d'énergie audio, à 12 images
   par seconde.
2. **Plan** (`plan_bestof`) : fusion pondérée des deux signaux, détection des
   coupures de scène et des moments forts (seuil moyenne + k × écart-type,
   calculé sur une fenêtre glissante de 30 s).
3. **Sélection** (`select_bestof_segments`) : les moments forts du meilleur au
   moins bon, avec une marge de 0,5 s, une durée minimale de 1,5 s par extrait
   et des bornes calées sur les coupures de scène proches ; complétés si besoin
   par les scènes au meilleur score moyen.
4. **Montage** (`export_best_of`) : ffmpeg recolle les extraits, avec un fondu
   sonore de 80 ms à chaque raccord.

## Technologies

Python, Flask, OpenCV, NumPy, Matplotlib et ffmpeg (via imageio-ffmpeg).

## Installation locale

Cloner le dépôt GitHub :

```bash
git clone https://github.com/Cyriacccc/P2I.git
cd P2I/video-assistant
```

Créer et activer un environnement virtuel à la racine du dépôt :

```powershell
python -m venv ..\.venv
..\.venv\Scripts\Activate.ps1
```

Installer les dépendances :

```bash
python -m pip install -r requirements.txt
```

## Lancer l'application Web

Depuis le dossier `video-assistant` :

```bash
python -m app.web
```

Ouvrir ensuite l'adresse suivante dans un navigateur :

http://127.0.0.1:5000

## Utilisation

1. Ouvrir l'interface Web.
2. Importer une vidéo dans un format accepté par l'application.
3. Lancer l'analyse.
4. Prévisualiser puis télécharger le Best Of généré.

La durée du traitement dépend notamment de la durée et de la résolution de la vidéo.

## Structure du projet

- `app/` : code Python, interface Web et modules d'analyse.
- `app/templates/` : pages HTML.
- `app/static/` : fichiers CSS et JavaScript.
- `tests/` : tests automatisés.
- `data/` : données et vidéos de test locales.
- `outputs/` : résultats générés localement.

Les vidéos de test et les résultats générés ne sont pas nécessaires au lancement du projet et ne doivent pas être ajoutés au dépôt public.

## Lancer les tests

Depuis le dossier `video-assistant` :

```bash
python -m pip install -r requirements-dev.txt
python -m ruff check app tests     # style du code
python -m pytest -v --cov          # tests et couverture
```

Les tests tournent aussi automatiquement sur GitHub à chaque push
(`.github/workflows/tests.yml`), sous Linux comme sur Render. Ils comprennent
un test de bout en bout qui génère une vidéo et produit un vrai Best Of avec
ffmpeg.

## Évaluer l'algorithme

`app/evaluate.py` compare le Best Of aux moments forts annotés à la main et
calcule, pour chaque préréglage, la **précision** (part du Best Of qui est
vraiment un moment fort), le **rappel** (part des moments forts retrouvés) et
le **F1**.

1. Pour chaque vidéo de test, créer un CSV d'annotations (en secondes) :

   ```csv
   start,end
   12.5,18
   43,47.2
   ```

2. Lancer l'évaluation (plusieurs paires vidéo / annotations possibles) :

   ```bash
   python -m app.evaluate data/samples/video1.mp4 data/samples/video1.csv --min 30 --max 60
   ```

Le tableau s'affiche dans le terminal et est enregistré dans
`outputs/evaluation.csv`, avec un graphique `outputs/evaluation.png`.
L'évaluation compare les trois préréglages et les variantes de l'algorithme
(seuil global ou local, avec ou sans attaques sonores) pour mesurer l'apport
de chaque amélioration.

## Documentation

- `docs/architecture.md` : schémas du pipeline et de l'application, choix techniques.
- `docs/demo.md` : préparer la démonstration (liste de vérification, plan B).

## Déploiement sur Render

Réglages du service Web Render :

- **Root Directory** : `video-assistant`
- **Build Command** : `pip install -r requirements.txt`
- **Start Command** : `gunicorn app.web:app`

Le fichier `gunicorn.conf.py` est chargé automatiquement et configure :
un seul processus (les tâches et la mémoire sont partagées), 4 threads,
un délai de 600 s (au lieu de 30 s) et l'écoute sur le port fourni par Render.
Ne pas ajouter `-w`/`--workers` ni `--timeout` à la commande de démarrage :
ils remplaceraient ces réglages.

Variables d'environnement facultatives :

- `EXPORT_PRESET` (défaut `veryfast`) et `EXPORT_THREADS` (défaut `1`) : encodage du Best Of.
- `DECODE_THREADS` (défaut `1`) : fils de décodage pour l'analyse.
- `ANALYSIS_FPS` (défaut `12`) : images par seconde analysées (le montage garde toutes les images).
- `LOCAL_WINDOW_SECONDS` (défaut `30`) : fenêtre du seuil local des moments forts (`0` = seuil global).
- `ONSET_WEIGHT` (défaut `0`) : part des attaques sonores dans le score audio (`0.5` pour les activer).
- `EXPORT_MAX_SIZE` (défaut `1280`) : plus grand côté du Best Of exporté (`1920` pour du 1080p).
- `JOB_RETENTION_HOURS` (défaut `6`) : durée de conservation des vidéos générées.
- `MAX_VIDEO_DURATION_SECONDS` (défaut `600`) : durée maximale d'une vidéo envoyée (`0` = sans limite).
- `APP_PASSWORD` (vide par défaut) : si défini, le navigateur demande ce mot de passe
  (avec n'importe quel identifiant) avant d'ouvrir le site.

Sur l'offre gratuite (512 Mo de RAM, CPU partagé), le traitement est lent :
privilégier des vidéos courtes. Si le serveur est arrêté par manque de
mémoire, l'interface l'indique après le redémarrage.

Pour ne déployer que si les tests GitHub réussissent : dans Render,
**Settings → Auto-Deploy → After CI Checks Pass**. Indiquer aussi
**Health Check Path** : `/healthz`.

Le disque de Render est effacé à chaque redémarrage : l'historique affiché
dans la page ne garde que des liens, valables tant que le serveur conserve
les vidéos (`JOB_RETENTION_HOURS`).

## Limites

Le temps de traitement dépend des ressources disponibles. Un hébergement public devra être configuré pour gérer les limites de taille des fichiers, la mémoire, la durée des analyses et le stockage temporaire.

## Auteur

Projet étudiant réalisé dans le cadre du P2I à l'ENSC Bordeaux INP.


