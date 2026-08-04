"""
verifier_installation.py
------------------------
Diagnostic complet AVANT la soutenance.
Verifie en une commande que tout est en place : bibliotheques, GPU,
modele, configuration email, video de demo.

Utilisation :
    python verifier_installation.py
"""

from __future__ import annotations

import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent

OK = "[ OK ]"
KO = "[ KO ]"
INFO = "[INFO]"

problemes: list[str] = []


def titre(texte: str) -> None:
    print("\n" + "-" * 62)
    print(" " + texte)
    print("-" * 62)


def echec(message: str, solution: str) -> None:
    print(f"{KO} {message}")
    print(f"       -> {solution}")
    problemes.append(message)


# ----------------------------------------------------------------------
titre("1. VERSION DE PYTHON")

version = sys.version_info
print(f"{INFO} Python {version.major}.{version.minor}.{version.micro}")
if version < (3, 9):
    echec("Python trop ancien", "Installe Python 3.10 ou plus recent")
else:
    print(f"{OK} Version compatible")

# ----------------------------------------------------------------------
titre("2. BIBLIOTHEQUES")

for module, paquet in [
    ("cv2", "opencv-python"),
    ("ultralytics", "ultralytics"),
    ("dotenv", "python-dotenv"),
    ("torch", "torch"),
]:
    try:
        importe = __import__(module)
        v = getattr(importe, "__version__", "?")
        print(f"{OK} {paquet:<16} version {v}")
    except ImportError:
        echec(f"{paquet} non installe", f"pip install {paquet}")

try:
    import lap  # noqa: F401
    print(f"{OK} {'lap':<16} (tracker ByteTrack)")
except ImportError:
    echec("lap non installe (necessaire au suivi)", "pip install lap")

# ----------------------------------------------------------------------
titre("3. GPU / CUDA")

try:
    import torch

    if torch.cuda.is_available():
        nom = torch.cuda.get_device_name(0)
        vram = torch.cuda.get_device_properties(0).total_memory / 1024 ** 3
        print(f"{OK} GPU : {nom} ({vram:.1f} Go)")
        print(f"{INFO} CUDA {torch.version.cuda} | PyTorch {torch.__version__}")
    else:
        print(f"{INFO} Pas de GPU CUDA detecte : tout tournera sur le processeur.")
        print(f"{INFO} La detection reste possible (plus lente).")
        print(f"{INFO} Pour activer le GPU, voir README section 2.3.")
except ImportError:
    pass

# ----------------------------------------------------------------------
titre("4. MODELE")

try:
    from config import Config

    cfg = Config()
    chemin = cfg.chemin_modele()
    if chemin.exists():
        taille = chemin.stat().st_size / 1024 ** 2
        print(f"{OK} Modele trouve : {chemin.name} ({taille:.1f} Mo)")
        try:
            from ultralytics import YOLO

            from logique import classer_noms

            modele = YOLO(str(chemin))
            infraction, conforme = classer_noms(modele.names, cfg.classes_infraction)
            print(f"{INFO} Classes : {modele.names}")
            if infraction:
                noms_i = [modele.names[i] for i in sorted(infraction)]
                print(f"{OK} Classe(s) INFRACTION reconnue(s) : {noms_i}")
            else:
                echec(
                    "Aucune classe 'sans casque' reconnue automatiquement",
                    "Ajoute CLASSES_INFRACTION=<nom exact> dans le fichier .env",
                )
            if conforme:
                noms_c = [modele.names[i] for i in sorted(conforme)]
                print(f"{OK} Classe(s) conforme(s) : {noms_c}")
        except Exception as erreur:  # noqa: BLE001
            echec(f"Le modele n'a pas pu etre charge ({erreur})",
                  "Verifie que le fichier .pt n'est pas corrompu")
    else:
        echec(f"Modele absent : {chemin}",
              "Telecharge ou entraine des poids casque - README section 3")
except Exception as erreur:  # noqa: BLE001
    echec(f"config.py illisible ({erreur})", "Verifie le fichier .env")

# ----------------------------------------------------------------------
titre("5. CONFIGURATION EMAIL")

try:
    from config import Config

    cfg = Config()
    if not (RACINE / ".env").exists():
        echec("Fichier .env absent",
              "Copie .env.example en .env puis remplis-le - README section 4")
    else:
        print(f"{OK} Fichier .env present")

    soucis = cfg.verifier_email()
    if soucis:
        for s in soucis:
            echec(s, "README section 4")
    else:
        print(f"{OK} Expediteur    : {cfg.email_expediteur}")
        print(f"{OK} Destinataires : {', '.join(cfg.email_destinataires)}")
        print(f"{OK} Serveur SMTP  : {cfg.smtp_serveur}:{cfg.smtp_port}")
        print(f"{INFO} Teste l'envoi reel avec : python alerte_email.py")
except Exception:  # noqa: BLE001
    pass

# ----------------------------------------------------------------------
titre("6. VIDEO DE DEMONSTRATION")

dossier_videos = RACINE / "videos"
extensions = (".mp4", ".avi", ".mov", ".mkv", ".webm")
videos = [f for f in dossier_videos.glob("*") if f.suffix.lower() in extensions] \
    if dossier_videos.exists() else []

if videos:
    for v in videos:
        print(f"{OK} {v.name} ({v.stat().st_size / 1024 ** 2:.1f} Mo)")
else:
    echec("Aucune video dans le dossier videos/",
          "Depose une video de motos ici - README section 5")

# ----------------------------------------------------------------------
titre("RESULTAT")

if problemes:
    print(f"\n{KO} {len(problemes)} point(s) a corriger :\n")
    for i, p in enumerate(problemes, 1):
        print(f"   {i}. {p}")
    print("\nCorrige-les puis relance : python verifier_installation.py\n")
    sys.exit(1)
else:
    print("\n" + OK + " TOUT EST PRET.\n")
    print("   Lance la demonstration avec :")
    print("      python detection.py --source videos/demo.mp4\n")
