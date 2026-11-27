# Architecture de FRAME — Video Assistant

Ce document décrit comment l'application est construite et pourquoi les
principaux choix techniques ont été faits. Les schémas sont au format
Mermaid (affichés directement par GitHub).

## 1. Vue d'ensemble

FRAME est une application web : l'utilisateur envoie une vidéo depuis son
navigateur, le serveur l'analyse et renvoie un Best Of monté automatiquement.

```mermaid
flowchart LR
    U["Navigateur<br/>(HTML, CSS, JavaScript)"]
    subgraph Render["Serveur Render (offre gratuite : 512 Mo, CPU partagé)"]
        G["gunicorn<br/>1 processus, 4 threads"]
        F["Flask<br/>app/web.py"]
        Q["File de tâches<br/>1 analyse à la fois"]
        P["Pipeline d'analyse<br/>app/analyze_video.py"]
        FF["ffmpeg<br/>(imageio-ffmpeg)"]
        D[("Disque temporaire<br/>vidéos, résultats,<br/>état des tâches JSON")]
    end

    U -- "1. envoi de la vidéo (POST /api/generate)" --> G
    G --> F
    F -- "2. tâche en arrière-plan" --> Q
    Q --> P
    P <--> FF
    P --> D
    F <--> D
    U -- "3. suivi toutes les 2,5 s (GET /api/status)" --> F
    U -- "4. lecture / téléchargement" --> F
```

**Point clé :** l'analyse peut durer plusieurs minutes. Le serveur répond donc
tout de suite (code 202), traite la vidéo dans un thread séparé, et le
navigateur vient demander l'avancement régulièrement. L'état de chaque tâche
est écrit dans un fichier JSON : il survit à une requête traitée par un autre
thread et permet de signaler proprement un redémarrage du serveur.

## 2. Le pipeline d'analyse

```mermaid
flowchart TD
    V[/"Vidéo source"/] --> M["Mouvement<br/>différence entre images<br/>+ variation d'histogramme<br/>(12 images/s, 640×360, gris)"]
    V --> A["Audio<br/>énergie par tranche<br/>(+ attaques sonores en option)"]
    M --> N["Normalisation 0–1<br/>et fusion pondérée<br/>(vidéo 0,7 · audio 0,3)"]
    A --> N
    M --> C["Coupures de scène<br/>pics de mouvement"]
    N --> H["Moments forts<br/>score lissé > seuil local<br/>moyenne + k × écart-type"]
    H --> S["Sélection<br/>marge 0,5 s · durée min 1,5 s<br/>calage sur les coupures<br/>complément par les meilleures scènes"]
    C --> S
    S --> E["Montage ffmpeg<br/>extraits recollés<br/>fondu sonore 80 ms"]
    E --> B[/"Best Of (MP4)"/]
    S --> G["Graphiques + plan.json<br/>(éditeur d'extraits)"]
```

Le pipeline est découpé en trois fonctions :

| Étape | Fonction | Durée | Dépend des réglages ? |
|---|---|---|---|
| Signaux | `compute_signals` | longue (décodage) | non |
| Plan | `plan_bestof` | quelques millisecondes | oui |
| Montage | `export_best_of` | moyenne (encodage) | format de sortie |

Ce découpage permet de **refaire le montage sans réanalyser** (éditeur
d'extraits) et d'**évaluer plusieurs réglages** sur les mêmes signaux
(`app/evaluate.py`).

## 3. Cycle de vie d'une tâche

```mermaid
stateDiagram-v2
    [*] --> queued: vidéo reçue
    queued --> processing: thread disponible
    processing --> completed: Best Of créé
    processing --> failed: erreur
    processing --> cancelled: bouton Annuler
    queued --> cancelled: bouton Annuler
    completed --> queued: « Refaire le montage »
    processing --> failed: redémarrage du serveur (détecté au démarrage)
```

## 4. Choix techniques justifiés

| Choix | Alternative écartée | Raison |
|---|---|---|
| **ffmpeg appelé directement** pour lire et monter la vidéo | MoviePy | MoviePy analysait le texte affiché par ffmpeg et a cessé de fonctionner avec la version installée sur Render (format différent pour les vidéos DaVinci Resolve). Il faisait aussi transiter chaque image par Python, ce qui consommait beaucoup de mémoire. |
| **Lecture en flux** (audio et images) | charger toute la vidéo en mémoire | Le serveur gratuit n'a que 512 Mo : une piste audio de 10 min chargée d'un coup dépassait déjà 400 Mo. |
| **Analyse à 12 images/s, en 640×360, niveaux de gris** | toutes les images en pleine résolution | Repérer un moment fort ne demande pas toutes les images ; l'analyse est 2 à 5 fois plus rapide et la mémoire reste constante, même en 4K. Le montage final utilise toutes les images d'origine. |
| **Seuil moyenne + k × écart-type** | seuil fixe | S'adapte à chaque vidéo (une vidéo calme et une vidéo de sport n'ont pas la même échelle). |
| **Seuil local (fenêtre de 30 s)** | seuil global | Un moment fort se juge par rapport à son voisinage : les temps forts d'un passage calme ne sont plus écrasés par un passage très agité ailleurs. Un plancher évite de prendre le bruit pour un moment fort. |
| **Tâches en arrière-plan + suivi** | traitement pendant la requête | Une requête HTTP longue est coupée par le serveur (délai de 30 s par défaut) ; l'utilisateur voit en plus la progression et peut annuler. |
| **1 processus gunicorn, 1 analyse à la fois** | plusieurs processus | Une seule analyse tient dans la mémoire disponible ; les tâches suivantes attendent (position affichée). |
| **État des tâches en fichiers JSON** | mémoire du processus | Lisible par tous les threads, conservé si le processus redémarre ; permet de signaler une tâche interrompue. |
| **Tests automatiques (GitHub Actions, Linux)** | tests manuels | Reproduit l'environnement de Render ; un test de bout en bout produit un vrai Best Of avec ffmpeg. |

## 5. Organisation du code

| Fichier | Rôle |
|---|---|
| `app/web.py` | Serveur Flask : routes, file de tâches, annulation, remontage |
| `app/analyze_video.py` | Orchestration du pipeline (signaux → plan → montage) |
| `app/video_analysis.py` | Score de mouvement, coupures de scène |
| `app/analyze_audio.py` | Énergie audio et attaques sonores (flux spectral) |
| `app/highlight_detection.py` | Moments forts (seuil global ou local), sélection des extraits |
| `app/export.py` | Montage ffmpeg (formats, fondus) |
| `app/visualisation.py` | Graphiques d'analyse |
| `app/evaluate.py` | Évaluation précision / rappel / F1 face aux annotations |
| `app/static/app.js` | Interface : envoi, progression, éditeur, historique |
| `tests/` | 53 tests : algorithme, serveur, pipeline réel avec ffmpeg |

## 6. Limites connues

- **Stockage temporaire** : le disque de Render est effacé à chaque
  redémarrage ; les Best Of restent disponibles quelques heures seulement.
- **Puissance** : sur l'offre gratuite, une vidéo 4K peut demander plus de
  20 minutes de traitement.
- **Attaques sonores** : implémentées mais désactivées par défaut tant que
  l'évaluation sur de vraies vidéos n'a pas montré de gain.
