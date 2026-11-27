# Préparer la démonstration

Le serveur gratuit de Render s'endort après 15 minutes sans visite et met
environ 50 secondes à se réveiller ; une vidéo lourde peut demander plusieurs
minutes de traitement. Cette liste évite les mauvaises surprises le jour J.

## La veille

- [ ] Choisir **une vidéo de démo courte** (30 s à 1 min, 1080p au maximum,
      avec du son et des moments forts nets).
- [ ] La traiter une fois sur le site et **télécharger le Best Of** :
      c'est la sauvegarde si le réseau ou le serveur font défaut.
- [ ] **Faire une capture vidéo de l'interface** pendant une génération
      complète (Windows : `Win + Alt + R` avec la Xbox Game Bar), jusqu'à
      l'éditeur d'extraits et aux graphiques.
- [ ] Copier sur une clé USB : vidéo source, Best Of, capture, graphique
      d'évaluation (`outputs/evaluation.png`).
- [ ] Vérifier que l'onglet **Actions** de GitHub est vert (tests réussis).

## 10 minutes avant de passer

- [ ] Ouvrir `https://video-assistant-qtsm.onrender.com/healthz` pour
      réveiller le serveur. La réponse doit être `{"status": "ok", ...}`.
- [ ] Ouvrir le site, faire **Ctrl + F5**, vérifier que la page s'affiche.
- [ ] Laisser l'onglet ouvert (chaque visite repousse la mise en veille).

## Pendant la démo (déroulé conseillé, environ 4 min)

1. Présenter le problème : monter un Best Of à la main prend du temps.
2. Envoyer la vidéo avec le préréglage **Équilibré** ; montrer la jauge et
   l'estimation du temps restant.
3. Pendant le traitement : expliquer le pipeline (schéma de
   `docs/architecture.md`).
4. Lire le Best Of, puis montrer les **graphiques** : les passages retenus
   sont surlignés sur le score fusionné.
5. Ouvrir l'**éditeur** : revoir un extrait, ajuster ses bornes, l'ajouter,
   refaire le montage en quelques secondes (sans réanalyse).
6. Montrer le **graphique d'évaluation** (précision / rappel / F1).

## Si quelque chose ne marche pas

| Problème | Solution |
|---|---|
| Le site ne répond pas | Attendre 1 min (réveil), sinon passer à la capture vidéo |
| La génération est trop longue | Continuer l'explication du pipeline, puis montrer le Best Of préparé |
| Message d'erreur | Montrer le Best Of préparé ; noter le message pour plus tard |

## Conseil pour Render

Dans **Settings → Health Check Path**, indiquer `/healthz` : Render vérifie
alors que l'application répond vraiment avant de la déclarer en ligne.
