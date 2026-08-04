"""
entrainement.py
---------------
Affine (fine-tuning) un modele YOLO pre-entraine sur un dataset
"avec casque / sans casque" telecharge depuis Roboflow Universe.

Utilisation :
    python entrainement.py --data dataset/data.yaml
    python entrainement.py --data dataset/data.yaml --epochs 80 --batch 16

A la fin, les meilleurs poids sont copies automatiquement vers
modeles/casque.pt, pret a etre utilise par detection.py.

Reglages par defaut calibres pour une RTX 3060 6 Go.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent


def analyser_arguments() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Entrainement du modele casque.")
    p.add_argument("--data", default="dataset/data.yaml",
                   help="Chemin du fichier data.yaml fourni avec le dataset")
    p.add_argument("--modele-base", default="yolo26n.pt",
                   help="Poids de depart : yolo26n.pt (defaut), yolo11n.pt, yolov8n.pt...")
    p.add_argument("--epochs", type=int, default=60, help="Nombre d'epoques")
    p.add_argument("--imgsz", type=int, default=640, help="Taille des images")
    p.add_argument("--batch", type=int, default=8,
                   help="Taille du lot. 8 = sur pour 6 Go de VRAM, 16 si ca passe")
    p.add_argument("--device", default="0", help="'0' pour le GPU, 'cpu' sinon")
    p.add_argument("--workers", type=int, default=2,
                   help="Threads de chargement des donnees (2 recommande sous Windows)")
    p.add_argument("--patience", type=int, default=15,
                   help="Arret anticipe si aucune amelioration pendant N epoques")
    p.add_argument("--nom", default="casque", help="Nom du dossier de resultats")
    return p.parse_args()


def main() -> None:
    args = analyser_arguments()

    chemin_data = Path(args.data)
    if not chemin_data.is_absolute():
        chemin_data = RACINE / chemin_data
    if not chemin_data.exists():
        print(f"\n[ERREUR] Fichier data.yaml introuvable : {chemin_data}")
        print("         Telecharge un dataset au format YOLOv8 depuis Roboflow Universe,")
        print("         dezippe-le dans le dossier 'dataset/', puis relance.")
        print("         Voir README section 3.B.\n")
        sys.exit(1)

    from ultralytics import YOLO

    # --- Verification du GPU ---
    try:
        import torch
        if torch.cuda.is_available():
            nom_gpu = torch.cuda.get_device_name(0)
            vram = torch.cuda.get_device_properties(0).total_memory / 1024 ** 3
            print(f"GPU detecte : {nom_gpu} ({vram:.1f} Go de VRAM)")
        else:
            print("[ATTENTION] Aucun GPU CUDA detecte : l'entrainement se fera sur CPU")
            print("            (tres lent). Voir README section 2.3 pour installer")
            print("            PyTorch avec CUDA, ou utilise Google Colab.")
            args.device = "cpu"
            args.workers = 0
    except ImportError:
        pass

    print("\n" + "=" * 66)
    print(" ENTRAINEMENT DU MODELE 'CASQUE / SANS CASQUE'")
    print("=" * 66)
    print(f"  Modele de depart : {args.modele_base}")
    print(f"  Dataset          : {chemin_data}")
    print(f"  Epoques          : {args.epochs}")
    print(f"  Taille image     : {args.imgsz}")
    print(f"  Batch            : {args.batch}")
    print(f"  Peripherique     : {args.device}")
    print("=" * 66 + "\n")

    modele = YOLO(args.modele_base)

    resultats = modele.train(
        data=str(chemin_data),
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        device=args.device,
        workers=args.workers,
        patience=args.patience,
        project=str(RACINE / "runs"),
        name=args.nom,
        exist_ok=True,
        amp=True,        # precision mixte : ~2x plus rapide, moins de VRAM
        cache=False,     # ne pas charger tout le dataset en RAM
        plots=True,      # genere les courbes (utiles pour le rapport)
        seed=42,         # resultats reproductibles
    )

    # --- Recuperation des meilleurs poids ---
    dossier = Path(resultats.save_dir)
    meilleur = dossier / "weights" / "best.pt"

    if meilleur.exists():
        destination = RACINE / "modeles" / "casque.pt"
        destination.parent.mkdir(parents=True, exist_ok=True)

        # FILET DE SECURITE : on ne detruit jamais un modele qui fonctionne.
        # Si l'entrainement s'avere moins bon, il suffit de renommer la
        # sauvegarde en casque.pt pour revenir a l'etat precedent.
        sauvegarde = None
        if destination.exists():
            sauvegarde = destination.with_name("casque_precedent.pt")
            shutil.copy2(destination, sauvegarde)

        shutil.copy2(meilleur, destination)
        print("\n" + "=" * 66)
        print(" ENTRAINEMENT TERMINE")
        print("=" * 66)
        print(f"  Meilleurs poids  : {meilleur}")
        print(f"  Copies vers      : {destination}")
        if sauvegarde:
            print(f"  Ancien modele    : {sauvegarde.name} (conserve par securite)")
            print("                     Pour revenir en arriere, renomme-le en casque.pt")
        print(f"  Courbes/matrices : {dossier}")
        print("\n  Etape suivante :")
        print("     python detection.py --source videos/demo.mp4")
        print("=" * 66 + "\n")
    else:
        print(f"\n[ATTENTION] best.pt introuvable dans {dossier / 'weights'}")


if __name__ == "__main__":
    main()
