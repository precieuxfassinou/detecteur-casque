# Détecteur de motocycliste sans casque

*[English version](README.md)*

**Projet d'examen de vision par ordinateur, Master 1 génie logiciel, ISI Dakar**
Sujet 2 : détection en temps réel des motocyclistes circulant sans casque, avec alerte email automatique.

Le système analyse un flux vidéo (webcam, caméra réseau ou fichier), repère les motocyclistes ne portant pas de casque, capture une photo annotée de l'infraction et envoie un email au destinataire configuré, avec un mécanisme anti-spam à trois niveaux.

---

## 1. Démarrage rapide

```powershell
cd detecteur-casque
.\.venv\Scripts\activate
python detection.py --source videos/demo.mp4
```

Touches pendant l'exécution : `q` quitter, `p` pause, `e` forcer une alerte.

---

## 2. Ce que fait le système

```
   Flux vidéo                 YOLO26n entraîné            Décision
  ┌───────────┐              ┌──────────────┐          ┌──────────────┐
  │  webcam   │              │  détection   │          │ confirmation │
  │  RTSP     │─── frame ───▶│  avec/sans   │── boîtes▶│  + cooldowns │
  │  fichier  │              │   casque     │          │              │
  └───────────┘              └──────────────┘          └──────┬───────┘
                                    │                         │
                              ByteTrack                       ▼
                          (identifiant stable)         ┌──────────────┐
                                                       │ photo + CSV  │
                                                       │ email (async)│
                                                       └──────────────┘
```

Chaque image est analysée par le modèle. ByteTrack attribue un identifiant stable à chaque personne d'une image à l'autre. Sans lui, chaque frame serait une détection indépendante et le système enverrait des dizaines d'emails pour un seul motard.

Quand une infraction est confirmée, l'image annotée est sauvegardée, journalisée dans un CSV, et un email part **dans un fil d'exécution séparé** pour que la vidéo ne se fige pas pendant les 2 à 4 secondes du dialogue SMTP.

---

## 3. Installation

### 3.1. Prérequis

- **Windows 10/11**
- **Python 3.12** : PyTorch ne supporte pas encore 3.13+
- GPU NVIDIA recommandé (fonctionne sur processeur, plus lentement)

Vérifie ta version :

```powershell
py -0
```

Si `-V:3.12` n'apparaît pas, installe-le depuis [python.org](https://www.python.org/downloads/release/python-3129/) en cochant **« Add Python to PATH »**.

### 3.2. Emplacement du projet

> **Important** : ne place pas le projet dans un dossier `AppData\Local\Packages\...`. Ce conteneur Windows Store empêche la création d'un environnement virtuel et son contenu peut être effacé sans prévenir. Utilise un chemin court, par exemple `C:\Projets\detecteur-casque` ou le Bureau.

### 3.3. Environnement et dépendances

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\activate
python -m pip install --upgrade pip
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121
pip install -r requirements.txt
```

PyTorch pèse environ 2,5 Go, compte 10 à 15 minutes.

Vérifie que le GPU est reconnu :

```powershell
python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

Attendu : `2.5.1+cu121 True`

### 3.4. Configuration

```powershell
Copy-Item .env.example .env
notepad .env
```

Trois valeurs à renseigner :

| Variable | Valeur |
|---|---|
| `EMAIL_EXPEDITEUR` | ton adresse Gmail |
| `EMAIL_MOT_DE_PASSE` | mot de passe **d'application** Google, 16 caractères |
| `EMAIL_DESTINATAIRE` | adresse qui reçoit les alertes |

Le mot de passe d'application se génère sur [myaccount.google.com](https://myaccount.google.com), rubrique Sécurité, puis Validation en deux étapes (à activer d'abord), puis Mots de passe des applications. **Ce n'est pas ton mot de passe Gmail habituel** : Google refuse l'authentification SMTP avec celui-ci.

Le fichier `.env` ne doit jamais être partagé ni versionné : il est exclu par `.gitignore`.

### 3.5. Vérification

```powershell
python verifier_installation.py
```

Six contrôles : version de Python, bibliothèques, GPU, modèle, configuration email, vidéo de démonstration. Corrige ce qui est signalé en rouge avant d'aller plus loin.

---

## 4. Utilisation

### 4.1. Sources acceptées

```powershell
python detection.py --source videos/demo.mp4          # un fichier
python detection.py --source videos                    # tout un dossier
python detection.py --source a.mp4 b.mp4 c.mp4         # plusieurs fichiers
python detection.py --source 0                         # webcam
python detection.py --source 1                         # deuxième caméra
python detection.py --source rtsp://192.168.1.50/flux  # caméra IP
python detection.py --source http://serveur:8000/x.mp4 # flux HTTP
```

Les sources s'enchaînent automatiquement. Une source injoignable est signalée puis ignorée : les suivantes sont traitées quand même.

### 4.2. Options principales

| Option | Effet |
|---|---|
| `--sans-email` | détecte et capture, sans rien envoyer |
| `--conf 0.25` | abaisse le seuil de confiance |
| `--imgsz 1280` | analyse plus fine, utile sur les motards lointains |
| `--stride 3` | ne traite qu'une image sur 3, contre les saccades en direct |
| `--sans-affichage` | pas de fenêtre vidéo (mode serveur) |
| `--enregistrer` | enregistre la vidéo annotée |
| `--mode deux-etapes` | architecture alternative, voir §7 |

### 4.3. Flux YouTube en direct

Ultralytics passe par une bibliothèque fragile. Extrais l'URL avec `yt-dlp`, plus robuste :

```powershell
pip install yt-dlp
$url = yt-dlp -g -f "best[height<=720]" "URL_YOUTUBE" | Select-Object -First 1
python detection.py --source $url --stride 3
```

---

## 5. Réglages

Tout se pilote depuis `.env`. Les valeurs actuelles sont calibrées pour une **démonstration courte**.

| Variable | Démo | Production | Rôle |
|---|---|---|---|
| `SEUIL_CONFIANCE` | 0.30 | 0.45 | seuil de détection |
| `TAILLE_INFERENCE` | 1280 | 640 | résolution d'analyse |
| `FRAMES_CONFIRMATION` | 3 | 5 | images consécutives avant de confirmer |
| `COOLDOWN_PAR_INDIVIDU` | 30 s | 60 s | délai entre deux alertes pour le même motard |
| `COOLDOWN_GLOBAL` | 3 s | 15 s | délai entre deux alertes, tous motards confondus |
| `PAS_IMAGES` | 1 | 1 | traiter une image sur N |

En exploitation réelle on remonte les cooldowns : sur une artère passante, des valeurs de démonstration inonderaient la boîte du destinataire.

---

## 6. Le mécanisme anti-spam

Trois garde-fous cumulés, tous testés unitairement dans `test_logique.py`.

**Confirmation temporelle.** Une infraction n'est retenue qu'après N images consécutives. Une détection isolée due au flou de mouvement ou à une occlusion passagère ne déclenche rien. Le compteur repart à zéro dès qu'un casque est détecté sur le même individu.

**Cooldown par individu.** Un identifiant de suivi déjà signalé est ignoré pendant X secondes. C'est ce qui empêche le même motard de générer une alerte à chaque image pendant sa traversée du champ.

**Cooldown global.** Toutes motos confondues, un délai minimal sépare deux alertes. C'est le dernier rempart en circulation dense.

### Alertes groupées

Une image de circulation contient souvent plusieurs contrevenants simultanément. Le système les évalue **par image entière**, pas un par un : les infractions confirmées partent ensemble dans un seul email qui les liste, avec un tableau identifiant / classe / confiance.

C'est un défaut corrigé en cours de projet. En traitant les détections une par une, le premier contrevenant armait le cooldown global et masquait les suivants : le système signalait une infraction là où il y en avait trois. Le test `test_c_est_bien_ce_que_signaler_en_boucle_ratait` compare explicitement l'ancien comportement au nouveau.

Le journal CSV reçoit en revanche **une ligne par contrevenant**, pour rester exploitable.

---

## 7. Architecture en deux temps

Le mode `deux-etapes` existe pour les modèles entraînés sur des **vignettes recadrées**, un cas fréquent avec les jeux de données publics. Un tel modèle sait dire « cette tête porte-t-elle un casque ? » mais ne sait pas localiser une tête dans une scène.

```
frame ──▶ YOLO COCO ──▶ personnes + motos ──▶ filtrage ──▶ zone tête ──▶ modèle casque
                                              (piétons        (35% haut,     (classification)
                                               écartés)        70% central)
```

Ce mode n'est **pas nécessaire** avec le modèle actuel, qui est un vrai détecteur. Il est conservé, documenté et testé : il illustre comment contourner une limitation de jeu de données quand on ne peut pas en changer.

Réglages associés dans `.env` : `MODE`, `MODELE_PERSONNES`, `PROPORTION_TETE`, `SEUIL_PERSONNE`, `TAILLE_VIGNETTE`, `EXIGER_MOTO`.

---

## 8. Entraînement du modèle

### 8.1. Vérifier le jeu de données AVANT d'entraîner

**C'est l'étape la plus importante de tout le projet.** Un jeu de données mal formé produit des métriques flatteuses et un modèle inutilisable.

Crée un fichier `verifier_dataset.py` :

```python
import glob, statistics, sys

dossier = sys.argv[1] if len(sys.argv) > 1 else "dataset/train/labels"
aires, nb = [], []
for f in glob.glob(f"{dossier}/*.txt"):
    lignes = [l.split() for l in open(f).read().strip().splitlines() if l.strip()]
    nb.append(len(lignes))
    for l in lignes:
        aires.append(float(l[3]) * float(l[4]))

print(f"objets par image  : {statistics.mean(nb):.2f}  (max {max(nb)})")
print(f"aire mediane      : {statistics.median(aires):.4f}")
print(f"boites >50% image : {100*sum(1 for a in aires if a>0.5)/len(aires):.1f}%")
```

```powershell
python verifier_dataset.py dataset2/train/labels
```

**Signaux d'alarme :**

| Symptôme | Diagnostic |
|---|---|
| 1,00 objet par image, max 1 | ce n'est pas un jeu de détection |
| aire médiane proche de 1,000 | les boîtes couvrent l'image entière |
| 100 % de boîtes > 50 % | jeu de classification déguisé |

Un jeu de détection sain affiche plusieurs objets par image, une aire médiane faible (0,01 à 0,05) et une majorité de petits objets.

### 8.2. Lancer l'entraînement

```powershell
python entrainement.py --data dataset2/data.yaml --imgsz 704 --epochs 35 --batch 10 --nom casque_v2
```

| Option | Conseil |
|---|---|
| `--imgsz` | 704 ou plus si les objets sont petits, c'est le paramètre qui compte le plus |
| `--batch` | 10 tient sur 6 Go de VRAM ; descendre à 4 en cas de `CUDA out of memory` |
| `--epochs` | 35 suffit sur ~7000 images ; `patience=15` arrête plus tôt si ça stagne |
| `--nom` | dossier de résultats séparé, pour ne pas écraser un entraînement précédent |

Les meilleurs poids sont copiés vers `modeles/casque.pt`, et le modèle précédent sauvegardé en `casque_precedent.pt`. Pour revenir en arrière, il suffit de le renommer.

### 8.3. Résultats du modèle livré

Entraîné sur 7 308 images, 13 014 objets annotés, 35 époques.

| Classe | Précision | Rappel | mAP50 |
|---|---|---|---|
| with helmet | 0,881 | 0,807 | 0,879 |
| **without helmet** | 0,854 | **0,813** | 0,859 |
| **Global** | 0,867 | 0,810 | **0,869** |

Inférence : **3,6 ms par image**, soit environ 275 images/seconde sur RTX 3060.

Le chiffre à retenir est le **rappel de 0,813 sur « sans casque »** : sur 100 contrevenants, 81 sont repérés. Le mAP flatte, le rappel dit la vérité opérationnelle.

Graphiques dans `runs/casque_v2/` : `results.png` (courbes), `confusion_matrix.png`, et surtout **`val_batch0_labels.jpg` / `val_batch0_pred.jpg`** : vérité terrain et prédictions côte à côte sur des images jamais vues.

---

## 9. Tests

```powershell
python test_logique.py
```

30 tests, exécution en 3 millisecondes, **aucune dépendance** : ni GPU, ni modèle, ni internet, ni même OpenCV. Toute la logique métier vit dans `logique.py`, un module de Python pur.

| Groupe | Ce qui est vérifié |
|---|---|
| `TestReconnaissanceClasses` | adaptation automatique aux noms de classes de n'importe quel jeu de données |
| `TestGeometrieDeuxEtapes` | découpage de la zone tête, exclusion des piétons |
| `TestAlerteGroupee` | plusieurs contrevenants dans une seule alerte |
| `TestConfirmationTemporelle` | N images consécutives avant de confirmer |
| `TestAntiSpam` | double cooldown |
| `TestPlusieursVideos` | remise à zéro entre deux sources |
| `TestNettoyageMemoire` | oubli des identifiants disparus, pour un flux 24 h/24 |

Le piège classique que ces tests couvrent : `"Without Helmet"` contient le mot `"Helmet"`. Les mots d'infraction sont donc testés **en premier**, sinon toute infraction serait classée comme conforme.

---

## 10. Fichiers du projet

| Fichier | Rôle |
|---|---|
| `logique.py` | logique métier pure, aucune dépendance, entièrement testable |
| `detection.py` | pipeline vidéo, annotation, déclenchement des alertes |
| `alerte_email.py` | construction et envoi SMTP, indépendant de la vision |
| `config.py` | lecture du `.env`, valeurs par défaut, validation |
| `entrainement.py` | affinage du modèle, sauvegarde du précédent |
| `verifier_installation.py` | diagnostic en six points |
| `test_logique.py` | 30 tests unitaires |
| `.env` | configuration et identifiants, **jamais partagé** |

Sorties : `captures/` (photos JPEG et `journal_infractions.csv`), `runs/` (entraînements), `modeles/` (poids).

---

## 11. Dépannage

| Problème | Solution |
|---|---|
| `ensurepip returned non-zero exit status 1` | le projet est dans `AppData\Local\Packages` : déplace-le |
| `python3` ouvre le Microsoft Store | sous Windows c'est `python`, ou `py -3.12` |
| `Could not find a version that satisfies torch` | Python 3.13+ non supporté : installe 3.12 |
| `torch.cuda.is_available()` renvoie `False` | réinstalle PyTorch avec l'index `cu121` |
| `CUDA out of memory` à l'entraînement | `--batch 4` |
| Erreur de politique d'exécution PowerShell | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` |
| `SMTPAuthenticationError` | mot de passe d'application, pas le mot de passe Gmail |
| Aucune détection | `--conf 0.20 --imgsz 1280` |
| Cadres couvrant toute l'image | le jeu d'entraînement est un jeu de classification, voir §8.1 |
| Direct saccadé | `--stride 3 --imgsz 640` |
| Webcam introuvable | ferme Teams/Zoom/Discord, ou essaie `--source 1` |
| Rien à courte distance devant la webcam | recule : le modèle a été entraîné sur des têtes petites |

---

## 12. Limites connues

**Écart de domaine.** Le modèle est entraîné sur des scènes de circulation d'Asie du Sud. Sur une vidéo très dense où les motards se chevauchent et font moins de soixante pixels, le rappel chute.

**Casque tenu à la main.** Un casque porté au bras est classé comme conforme. Distinguer les deux exigerait une annotation par posture.

**Conditions dégradées.** Nuit, pluie et contre-jour ne sont pas représentés dans le jeu d'entraînement.

**Passager.** Le système ne distingue pas le conducteur du passager, alors que la réglementation les traite différemment dans certains pays.

**Le mAP est trompeur.** Un score élevé peut refléter un jeu de validation trivial plutôt qu'un bon modèle. Le rappel sur la classe qui compte, mesuré sur des images réelles, est le seul indicateur fiable.

---

## 13. Correspondance avec le sujet

| Exigence de l'énoncé | Où c'est implémenté |
|---|---|
| Capture continue (webcam, caméra, vidéo) | `detection.py`, `resoudre_sources()` |
| Détection des motocyclistes | modèle YOLO26n affiné |
| Présence ou absence de casque | classes `with helmet` / `without helmet` |
| Capture automatique de l'image | `_declencher_alerte()` |
| Bounding box visible sur la photo | `_annoter()`, image annotée avant sauvegarde |
| Email avec photo en pièce jointe | `alerte_email.py` |
| Mécanisme anti-spam | `logique.PolitiqueAlerte` |
| Archivage (optionnel) | `captures/` + `journal_infractions.csv` |
| Reconnaissance de plaque (évolution citée) | classe `licence` du premier jeu de données |

---

## 14. Note méthodologique

Ce projet a connu un premier entraînement affichant un mAP50 de **0,976**, un score quasi parfait. Sur vidéo réelle, ce modèle ne détectait presque rien et dessinait des cadres couvrant l'image entière.

L'inspection des annotations a révélé la cause : **chaque boîte du jeu de données couvrait 100 % de son image, avec un seul objet par image**. C'était un jeu de classification distribué au format détection. Prédire « toute l'image » donnait une intersection parfaite avec une vérité terrain identique : le score ne mesurait rien.

Le changement pour un vrai jeu de détection, vérifié cette fois **avant** l'entraînement, donne un mAP50 de 0,869 et fait passer les détections de 2 à 16 sur la même vidéo.

Un score ne vaut que ce que valent les données sur lesquelles il est calculé. La vérification tient en dix lignes de Python (§8.1) et aurait épargné deux heures et vingt minutes de calcul.
