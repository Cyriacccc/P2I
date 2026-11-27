# Configuration gunicorn, chargée automatiquement quand gunicorn est
# lancé depuis le dossier video-assistant (ex. sur Render) :
#
#     gunicorn app.web:app
#
# Les options passées en ligne de commande restent prioritaires.

import os

# Render fournit le port à utiliser dans la variable PORT.
bind = f"0.0.0.0:{os.environ.get('PORT', '10000')}"

# UN SEUL processus : la génération tourne dans un thread de ce processus
# et une seule analyse à la fois tient dans la mémoire d'une petite instance.
# (On ignore volontairement WEB_CONCURRENCY.)
workers = 1

# Plusieurs threads pour continuer à répondre (page, suivi d'avancement,
# prévisualisation) pendant qu'une vidéo est envoyée ou analysée.
worker_class = "gthread"
threads = 4

# L'envoi d'une grosse vidéo peut être long : le délai par défaut (30 s)
# tuait le processus en plein envoi ou en pleine analyse.
timeout = 600
graceful_timeout = 60

# Logs visibles dans le tableau de bord Render.
accesslog = "-"
errorlog = "-"
loglevel = "info"
capture_output = True
