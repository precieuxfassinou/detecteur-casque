# Plan de test — à dérouler demain matin

Soutenance : **mardi 04/08/2026**
Coche chaque case. Ne passe à l'étape suivante que si la précédente est verte.

---

## Avant tout

```powershell
cd C:\Users\preci\Desktop\detecteur-casque
.\.venv\Scripts\activate
```

Le prompt doit commencer par `(.venv)`. Sinon rien ne marchera.

---

## 1. L'entraînement s'est-il terminé ?

Dans la fenêtre où tournait `entrainement.py`, tu dois voir :

```
 ENTRAINEMENT TERMINE
  Meilleurs poids  : ...runs\casque\weights\best.pt
  Copies vers      : ...modeles\casque.pt
  Ancien modele    : casque_precedent.pt (conserve par securite)
```

**Si l'entraînement a planté ou n'a pas fini** → passe directement à l'étape 8 (retour arrière). Tu as un modèle qui fonctionne, la soutenance est sauvée.

Note le mAP50 final affiché dans le tableau de la dernière époque : `____________`
(Point de comparaison : 0.726 après la 1re époque.)

---

## 2. Diagnostic général

```powershell
python verifier_installation.py
```

Attendu : **6 sections vertes, `TOUT EST PRET`**.

Vérifie en particulier la section 4 :

```
[ OK ] Classe(s) INFRACTION reconnue(s) : ['Without Helmet']
[ OK ] Classe(s) conforme(s) : ['With Helmet']
```

Si `licence` apparaît comme ignorée, c'est normal et voulu.

---

## 3. Tests unitaires

```powershell
python test_logique.py
```

Attendu : **`Ran 18 tests ... OK`**

Garde cette sortie : c'est ta preuve de rigueur devant le jury.

---

## 4. Le nouveau modèle est-il meilleur ?

```powershell
python detection.py --source videos/demo.mp4 --conf 0.25 --sans-email
```

Observe la fenêtre et note :

| Critère | Ancien modèle | Nouveau modèle |
|---|---|---|
| Confiances typiques | 45–79 % | ____ |
| Motards sans casque manqués (aucun cadre) | ? | ____ |
| Faux positifs (cadre rouge sur quelqu'un avec casque) | ? | ____ |

**Décision :** si les confiances sont nettement plus hautes et les oublis moins nombreux → tu gardes. Sinon → étape 8.

---

## 5. Réglages de démonstration

Ouvre `.env` et vérifie :

```
SEUIL_CONFIANCE=0.30
FRAMES_CONFIRMATION=3
COOLDOWN_GLOBAL=3
COOLDOWN_PAR_INDIVIDU=30
```

Ces valeurs sont calibrées pour une démo courte. **Sache le justifier** : en exploitation réelle on remonte les cooldowns (60 s / 15 s) pour ne pas saturer le destinataire.

---

## 6. Chaîne complète avec email

```powershell
python detection.py --source videos/demo.mp4
```

À vérifier :

- [ ] Cadres rouges sur les motards sans casque, verts sur les autres
- [ ] Bandeau en haut : FPS, frames, alertes, emails OK
- [ ] Lignes `[ALERTE #n]` dans la console
- [ ] `[EMAIL OK]` juste après chaque alerte
- [ ] **Le compteur « Alertes emises » est égal à « Emails envoyes »** dans le résumé final
- [ ] Les emails sont bien arrivés dans la boîte de réception
- [ ] Chaque email contient la photo avec le cadre rouge visible
- [ ] Le dossier `captures\` contient les JPEG
- [ ] `captures\journal_infractions.csv` s'est rempli

---

## 7. Webcam

```powershell
python detection.py --source 0
```

- [ ] La fenêtre s'ouvre et affiche le flux en direct
- [ ] Test avec une vidéo de moto lue sur ton téléphone, présentée devant la caméra
- [ ] `q` ferme proprement

Si tu as un vrai casque sous la main : mets-le, enlève-le, observe si le cadre change de couleur. **Ne t'engage à cette démo devant le jury que si elle marche de façon fiable ici.**

---

## 8. Retour arrière (si le nouveau modèle est moins bon)

```powershell
cd modeles
Rename-Item casque.pt casque_entraine.pt
Rename-Item casque_precedent.pt casque.pt
cd ..
python verifier_installation.py
```

Tu retrouves exactement l'état d'hier soir, qui fonctionnait.

---

## 9. Multi-sources (bonus si tu as le temps)

```powershell
python detection.py --source videos
```

- [ ] Les vidéos s'enchaînent
- [ ] Un bilan par source, puis un résumé global

---

## 10. Supports pour la soutenance

Récupère depuis `runs\casque\` :

- [ ] `results.png` — courbes d'apprentissage (perte qui descend, mAP qui monte)
- [ ] `confusion_matrix.png` — ce que le modèle confond
- [ ] `labels.jpg` — répartition des classes du dataset

Ces trois images sont la preuve visuelle que tu as entraîné le modèle toi-même.

Prépare aussi :

- [ ] `captures\journal_infractions.csv` ouvert dans Excel
- [ ] Deux ou trois emails d'alerte visibles dans ta boîte
- [ ] `videos\demo.mp4` en secours si la webcam échoue

---

## Séquence de démonstration recommandée (5 min)

1. `python test_logique.py` → 18 tests verts. *« Ma logique métier est testée. »*
2. `python verifier_installation.py` → tout est vert. *« L'environnement est vérifiable en une commande. »*
3. `python detection.py --source videos/demo.mp4` → la détection tourne, les alertes partent.
4. Ouvrir la boîte mail en direct → l'email est arrivé avec la photo.
5. Montrer `results.png` → *« Voici l'entraînement, 50 époques sur 5204 images. »*

---

## Questions probables du jury

**« Pourquoi YOLO et pas un autre modèle ? »**
Détection en une seule passe, donc temps réel possible. Ultralytics fournit des poids pré-entraînés sur COCO, ce qui permet le transfert d'apprentissage avec peu de données.

**« Comment évitez-vous d'envoyer 100 emails pour un seul motard ? »**
Trois garde-fous cumulés : confirmation sur N frames consécutives, cooldown par identifiant de suivi, cooldown global. Les trois sont testés unitairement.

**« Comment savez-vous que c'est le même motard d'une image à l'autre ? »**
Le tracker ByteTrack attribue un identifiant stable. Sans lui, chaque image serait une détection indépendante.

**« Pourquoi l'email ne bloque-t-il pas la vidéo ? »**
L'envoi SMTP prend 2 à 4 secondes. Il part dans un thread séparé ; la boucle de détection continue. À la fermeture, le programme attend les envois en vol pour ne perdre aucune alerte.

**« Quelles sont les limites de votre système ? »**
Le dataset d'entraînement est composé de vignettes recadrées, alors que le déploiement se fait sur des scènes larges — c'est un écart de domaine (*domain gap*). Le modèle est aussi sensible à la nuit, à la pluie et aux occlusions. Un casque tenu à la main serait compté comme porté.

**« Comment le passeriez-vous en production ? »**
Remonter les cooldowns, ajouter la lecture de plaque (le dataset a déjà la classe `licence`), stocker les preuves dans un bucket plutôt qu'en local, et prévoir un tableau de bord plutôt que des emails individuels.
