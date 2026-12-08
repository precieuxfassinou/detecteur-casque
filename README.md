# Helmetless motorcyclist detector

*[Version française](README.fr.md)*

**Computer vision exam project, Master 1 in Software Engineering, ISI Dakar**
Topic 2: real-time detection of motorcyclists riding without a helmet, with automatic email alerts.

The system analyses a video stream (webcam, network camera or file), spots motorcyclists without a helmet, captures an annotated photo of the offence and emails it to the configured recipient, with a three-level anti-spam mechanism.

> The code, the configuration variables and the command-line options use French names (for example `--sans-email`, `SEUIL_CONFIANCE`). This README translates them where needed.

---

## 1. Quick start

```powershell
cd detecteur-casque
.\.venv\Scripts\activate
python detection.py --source videos/demo.mp4
```

Keys while running: `q` quit, `p` pause, `e` force an alert.

---

## 2. What the system does

```
   Video stream               Trained YOLO26n             Decision
  ┌───────────┐              ┌──────────────┐          ┌──────────────┐
  │  webcam   │              │  detection   │          │ confirmation │
  │  RTSP     │─── frame ───▶│  with/without│── boxes ▶│  + cooldowns │
  │  file     │              │   helmet     │          │              │
  └───────────┘              └──────────────┘          └──────┬───────┘
                                    │                         │
                              ByteTrack                       ▼
                            (stable ID)                ┌──────────────┐
                                                       │ photo + CSV  │
                                                       │ email (async)│
                                                       └──────────────┘
```

Each frame is analysed by the model. ByteTrack gives every person a stable ID from one frame to the next. Without it, each frame would be an independent detection and the system would send dozens of emails for a single rider.

When an offence is confirmed, the annotated image is saved and logged in a CSV, and the email is sent **in a separate thread** so the video does not freeze during the 2 to 4 seconds of the SMTP exchange.

---

## 3. Installation

### 3.1. Requirements

- **Windows 10/11**
- **Python 3.12**: PyTorch does not support 3.13+ yet
- An NVIDIA GPU is recommended (it also runs on CPU, more slowly)

Check your version:

```powershell
py -0
```

If `-V:3.12` is not listed, install it from [python.org](https://www.python.org/downloads/release/python-3129/) and tick **"Add Python to PATH"**.

### 3.2. Project location

> **Important**: do not put the project in an `AppData\Local\Packages\...` folder. This Windows Store container prevents creating a virtual environment, and its content can be wiped without warning. Use a short path, for example `C:\Projects\detecteur-casque` or the Desktop.

### 3.3. Environment and dependencies

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\activate
python -m pip install --upgrade pip
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121
pip install -r requirements.txt
```

PyTorch is about 2.5 GB, so allow 10 to 15 minutes.

Check that the GPU is detected:

```powershell
python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

Expected: `2.5.1+cu121 True`

### 3.4. Configuration

```powershell
Copy-Item .env.example .env
notepad .env
```

Three values to fill in:

| Variable | Value |
|---|---|
| `EMAIL_EXPEDITEUR` | your Gmail address (sender) |
| `EMAIL_MOT_DE_PASSE` | a Google **app password**, 16 characters |
| `EMAIL_DESTINATAIRE` | the address that receives the alerts |

The app password is generated at [myaccount.google.com](https://myaccount.google.com), under Security, then 2-Step Verification (enable it first), then App passwords. **It is not your usual Gmail password**: Google refuses SMTP authentication with that one.

The `.env` file must never be shared or committed: it is excluded by `.gitignore`.

### 3.5. Check

```powershell
python verifier_installation.py
```

Six checks: Python version, libraries, GPU, model, email configuration, demo video. Fix anything shown in red before going further.

---

## 4. Usage

### 4.1. Accepted sources

```powershell
python detection.py --source videos/demo.mp4          # one file
python detection.py --source videos                    # a whole folder
python detection.py --source a.mp4 b.mp4 c.mp4         # several files
python detection.py --source 0                         # webcam
python detection.py --source 1                         # second camera
python detection.py --source rtsp://192.168.1.50/flux  # IP camera
python detection.py --source http://serveur:8000/x.mp4 # HTTP stream
```

Sources are processed one after another. An unreachable source is reported and skipped; the next ones are still processed.

### 4.2. Main options

| Option | Effect |
|---|---|
| `--sans-email` | detect and capture without sending anything |
| `--conf 0.25` | lower the confidence threshold |
| `--imgsz 1280` | finer analysis, useful for distant riders |
| `--stride 3` | process one frame out of 3, against stuttering on live streams |
| `--sans-affichage` | no video window (server mode) |
| `--enregistrer` | record the annotated video |
| `--mode deux-etapes` | alternative two-stage architecture, see §7 |

### 4.3. Live YouTube streams

Ultralytics relies on a fragile library for this. Extract the URL with `yt-dlp`, which is more robust:

```powershell
pip install yt-dlp
$url = yt-dlp -g -f "best[height<=720]" "YOUTUBE_URL" | Select-Object -First 1
python detection.py --source $url --stride 3
```

---

## 5. Settings

Everything is controlled from `.env`. The current values are tuned for a **short demo**.

| Variable | Demo | Production | Role |
|---|---|---|---|
| `SEUIL_CONFIANCE` | 0.30 | 0.45 | detection threshold |
| `TAILLE_INFERENCE` | 1280 | 640 | analysis resolution |
| `FRAMES_CONFIRMATION` | 3 | 5 | consecutive frames before confirming |
| `COOLDOWN_PAR_INDIVIDU` | 30 s | 60 s | delay between two alerts for the same rider |
| `COOLDOWN_GLOBAL` | 3 s | 15 s | delay between two alerts, all riders combined |
| `PAS_IMAGES` | 1 | 1 | process one frame out of N |

In real use the cooldowns go up: on a busy road, demo values would flood the recipient's inbox.

---

## 6. The anti-spam mechanism

Three combined safeguards, all unit tested in `test_logique.py`.

**Temporal confirmation.** An offence is only kept after N consecutive frames. A one-off detection caused by motion blur or a brief occlusion triggers nothing. The counter resets as soon as a helmet is detected on the same person.

**Per-person cooldown.** A tracking ID that has already been reported is ignored for X seconds. This stops the same rider from triggering an alert on every frame while crossing the field of view.

**Global cooldown.** Across all motorcycles, a minimum delay separates two alerts. This is the last safeguard in dense traffic.

### Grouped alerts

A traffic frame often contains several offenders at once. The system evaluates them **per whole frame**, not one by one: the confirmed offences leave together in a single email that lists them, with an ID / class / confidence table.

This was a bug fixed during the project. When detections were handled one by one, the first offender armed the global cooldown and hid the others: the system reported one offence where there were three. The test `test_c_est_bien_ce_que_signaler_en_boucle_ratait` explicitly compares the old behaviour with the new one.

The CSV log, on the other hand, gets **one line per offender**, so it stays usable.

---

## 7. Two-stage architecture

The `deux-etapes` (two-stage) mode exists for models trained on **cropped thumbnails**, a frequent case with public datasets. Such a model can answer "is this head wearing a helmet?" but cannot locate a head in a scene.

```
frame ──▶ YOLO COCO ──▶ people + motorcycles ──▶ filtering ──▶ head area ──▶ helmet model
                                              (pedestrians       (top 35%,      (classification)
                                               removed)          central 70%)
```

This mode is **not needed** with the current model, which is a real detector. It is kept, documented and tested: it shows how to work around a dataset limitation when the dataset cannot be changed.

Related settings in `.env`: `MODE`, `MODELE_PERSONNES`, `PROPORTION_TETE`, `SEUIL_PERSONNE`, `TAILLE_VIGNETTE`, `EXIGER_MOTO`.

---

## 8. Training the model

### 8.1. Check the dataset BEFORE training

**This is the most important step of the whole project.** A badly built dataset produces flattering metrics and a useless model.

Create a `verifier_dataset.py` file:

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

The script prints the objects per image, the median box area and the share of boxes larger than 50 % of the image.

**Warning signs:**

| Symptom | Diagnosis |
|---|---|
| 1.00 object per image, max 1 | this is not a detection dataset |
| median area close to 1.000 | the boxes cover the whole image |
| 100 % of boxes > 50 % | a classification dataset in disguise |

A healthy detection dataset shows several objects per image, a small median area (0.01 to 0.05) and a majority of small objects.

### 8.2. Run the training

```powershell
python entrainement.py --data dataset2/data.yaml --imgsz 704 --epochs 35 --batch 10 --nom casque_v2
```

| Option | Advice |
|---|---|
| `--imgsz` | 704 or more if the objects are small; this is the parameter that matters most |
| `--batch` | 10 fits in 6 GB of VRAM; go down to 4 on `CUDA out of memory` |
| `--epochs` | 35 is enough for ~7,000 images; `patience=15` stops earlier if it plateaus |
| `--nom` | separate results folder, so a previous training run is not overwritten |

The best weights are copied to `modeles/casque.pt`, and the previous model is saved as `casque_precedent.pt`. To roll back, just rename it.

### 8.3. Results of the delivered model

Trained on 7,308 images, 13,014 annotated objects, 35 epochs.

| Class | Precision | Recall | mAP50 |
|---|---|---|---|
| with helmet | 0.881 | 0.807 | 0.879 |
| **without helmet** | 0.854 | **0.813** | 0.859 |
| **Overall** | 0.867 | 0.810 | **0.869** |

Inference: **3.6 ms per image**, about 275 images per second on an RTX 3060.

The number that matters is the **0.813 recall on "without helmet"**: out of 100 offenders, 81 are detected. mAP flatters; recall tells the operational truth.

Charts in `runs/casque_v2/`: `results.png` (curves), `confusion_matrix.png`, and above all **`val_batch0_labels.jpg` / `val_batch0_pred.jpg`**: ground truth and predictions side by side on unseen images.

---

## 9. Tests

```powershell
python test_logique.py
```

30 tests, running in 3 milliseconds, with **no dependencies**: no GPU, no model, no internet, not even OpenCV. All the business logic lives in `logique.py`, a pure Python module.

| Group | What is checked |
|---|---|
| `TestReconnaissanceClasses` | automatic adaptation to the class names of any dataset |
| `TestGeometrieDeuxEtapes` | head-area cropping, pedestrian exclusion |
| `TestAlerteGroupee` | several offenders in a single alert |
| `TestConfirmationTemporelle` | N consecutive frames before confirming |
| `TestAntiSpam` | double cooldown |
| `TestPlusieursVideos` | reset between two sources |
| `TestNettoyageMemoire` | forgetting IDs that have disappeared, for a 24/7 stream |

The classic trap these tests cover: `"Without Helmet"` contains the word `"Helmet"`. Offence words are therefore checked **first**, otherwise every offence would be classified as compliant.

---

## 10. Project files

| File | Role |
|---|---|
| `logique.py` | pure business logic, no dependencies, fully testable |
| `detection.py` | video pipeline, annotation, alert triggering |
| `alerte_email.py` | building and sending the SMTP email, independent of the vision part |
| `config.py` | reads `.env`, default values, validation |
| `entrainement.py` | model fine-tuning, keeps the previous model |
| `verifier_installation.py` | six-point diagnostic |
| `test_logique.py` | 30 unit tests |
| `.env` | configuration and credentials, **never shared** |

Outputs: `captures/` (JPEG photos and `journal_infractions.csv`), `runs/` (training runs), `modeles/` (weights).

---

## 11. Troubleshooting

| Problem | Solution |
|---|---|
| `ensurepip returned non-zero exit status 1` | the project is in `AppData\Local\Packages`: move it |
| `python3` opens the Microsoft Store | on Windows use `python`, or `py -3.12` |
| `Could not find a version that satisfies torch` | Python 3.13+ is not supported: install 3.12 |
| `torch.cuda.is_available()` returns `False` | reinstall PyTorch with the `cu121` index |
| `CUDA out of memory` during training | `--batch 4` |
| PowerShell execution policy error | `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` |
| `SMTPAuthenticationError` | use an app password, not the Gmail password |
| No detections | `--conf 0.20 --imgsz 1280` |
| Boxes covering the whole image | the training set is a classification dataset, see §8.1 |
| Stuttering live stream | `--stride 3 --imgsz 640` |
| Webcam not found | close Teams/Zoom/Discord, or try `--source 1` |
| Nothing detected up close in front of the webcam | step back: the model was trained on small heads |

---

## 12. Known limitations

**Domain gap.** The model is trained on South Asian traffic scenes. On a very dense video where riders overlap and are smaller than sixty pixels, recall drops.

**Helmet held in the hand.** A helmet carried on the arm is classified as compliant. Telling the two apart would require posture-level annotation.

**Degraded conditions.** Night, rain and backlight are not represented in the training set.

**Passenger.** The system does not distinguish the rider from the passenger, although regulations treat them differently in some countries.

**mAP is misleading.** A high score can reflect a trivial validation set rather than a good model. Recall on the class that matters, measured on real images, is the only reliable indicator.

---

## 13. Mapping to the assignment

| Requirement | Where it is implemented |
|---|---|
| Continuous capture (webcam, camera, video) | `detection.py`, `resoudre_sources()` |
| Motorcyclist detection | fine-tuned YOLO26n model |
| Helmet present or absent | classes `with helmet` / `without helmet` |
| Automatic image capture | `_declencher_alerte()` |
| Visible bounding box on the photo | `_annoter()`, image annotated before saving |
| Email with the photo attached | `alerte_email.py` |
| Anti-spam mechanism | `logique.PolitiqueAlerte` |
| Archiving (optional) | `captures/` + `journal_infractions.csv` |
| Licence plate recognition (suggested extension) | `licence` class of the first dataset |

---

## 14. Methodological note

A first training run in this project reached a mAP50 of **0.976**, an almost perfect score. On real video, that model detected almost nothing and drew boxes covering the whole image.

Inspecting the annotations revealed the cause: **every box in the dataset covered 100 % of its image, with a single object per image**. It was a classification dataset distributed in detection format. Predicting "the whole image" gave a perfect overlap with an identical ground truth, so the score measured nothing.

Switching to a real detection dataset, checked **before** training this time, gives a mAP50 of 0.869 and raises detections from 2 to 16 on the same video.

A score is only worth as much as the data it is computed on. The check fits in ten lines of Python (§8.1) and would have saved two hours and twenty minutes of compute.
