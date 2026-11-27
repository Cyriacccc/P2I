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

## Technologies

Python, Flask, OpenCV, NumPy, Pandas, Matplotlib et ffmpeg (via imageio-ffmpeg).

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
python -m pytest -v
```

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
- `EXPORT_MAX_SIZE` (défaut `1280`) : plus grand côté du Best Of exporté (`1920` pour du 1080p).
- `JOB_RETENTION_HOURS` (défaut `6`) : durée de conservation des vidéos générées.
- `MAX_VIDEO_DURATION_SECONDS` (défaut `600`) : durée maximale d'une vidéo envoyée (`0` = sans limite).
- `APP_PASSWORD` (vide par défaut) : si défini, le navigateur demande ce mot de passe
  (avec n'importe quel identifiant) avant d'ouvrir le site.

Sur l'offre gratuite (512 Mo de RAM, CPU partagé), le traitement est lent :
privilégier des vidéos courtes. Si le serveur est arrêté par manque de
mémoire, l'interface l'indique après le redémarrage.

## Limites

Le temps de traitement dépend des ressources disponibles. Un hébergement public devra être configuré pour gérer les limites de taille des fichiers, la mémoire, la durée des analyses et le stockage temporaire.

## Auteur

Projet étudiant réalisé dans le cadre du P2I à l'ENSC Bordeaux INP.


