"""
config.py
---------
Centralise toute la configuration du projet.

Principe : AUCUN identifiant n'est écrit en dur dans le code.
Tout vient du fichier `.env` (qui n'est jamais partagé).
Si `.env` est absent, on utilise des valeurs par défaut raisonnables.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# python-dotenv est la methode standard, mais on prevoit une solution de repli
# maison : ainsi config.py et test_logique.py fonctionnent meme sur une machine
# ou rien n'est encore installe.
try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover

    def load_dotenv(chemin) -> bool:
        """Lecteur .env minimaliste (repli si python-dotenv est absent)."""
        chemin = Path(chemin)
        if not chemin.exists():
            return False
        for ligne in chemin.read_text(encoding="utf-8").splitlines():
            ligne = ligne.strip()
            if not ligne or ligne.startswith("#") or "=" not in ligne:
                continue
            cle, _, valeur = ligne.partition("=")
            valeur = valeur.strip().strip('"').strip("'")
            os.environ.setdefault(cle.strip(), valeur)
        return True


# Racine du projet = dossier qui contient ce fichier
RACINE = Path(__file__).resolve().parent

# Charge le fichier .env s'il existe
load_dotenv(RACINE / ".env")


def _texte(cle: str, defaut: str = "") -> str:
    return os.getenv(cle, defaut).strip()


def _entier(cle: str, defaut: int) -> int:
    try:
        return int(_texte(cle, str(defaut)))
    except ValueError:
        return defaut


def _decimal(cle: str, defaut: float) -> float:
    try:
        return float(_texte(cle, str(defaut)))
    except ValueError:
        return defaut


def _booleen(cle: str, defaut: bool) -> bool:
    return _texte(cle, str(defaut)).lower() in ("1", "true", "vrai", "oui", "yes", "on")


def _liste(cle: str) -> list[str]:
    brut = _texte(cle)
    return [x.strip() for x in brut.split(",") if x.strip()]


@dataclass
class Config:
    """Toute la configuration du système, en un seul objet."""

    # --- Email ---
    email_expediteur: str = field(default_factory=lambda: _texte("EMAIL_EXPEDITEUR"))
    email_mot_de_passe: str = field(default_factory=lambda: _texte("EMAIL_MOT_DE_PASSE"))
    email_destinataires: list[str] = field(default_factory=lambda: _liste("EMAIL_DESTINATAIRE"))
    smtp_serveur: str = field(default_factory=lambda: _texte("SMTP_SERVEUR", "smtp.gmail.com"))
    smtp_port: int = field(default_factory=lambda: _entier("SMTP_PORT", 465))
    email_actif: bool = field(default_factory=lambda: _booleen("EMAIL_ACTIF", True))

    # --- Modèle ---
    modele: str = field(default_factory=lambda: _texte("MODELE", "modeles/casque.pt"))
    seuil_confiance: float = field(default_factory=lambda: _decimal("SEUIL_CONFIANCE", 0.45))
    device: str = field(default_factory=lambda: _texte("DEVICE", "0"))
    # Resolution d'analyse. 640 = valeur d'entrainement. Sur une scene large
    # (1920x1080) ou les motards sont petits, monter a 1280 augmente nettement
    # le nombre de detections, au prix de la vitesse.
    imgsz: int = field(default_factory=lambda: _entier("TAILLE_INFERENCE", 640))
    # Ne traiter qu'une image sur N. Sur un flux en direct, decoder et
    # analyser les 30 images/seconde d'une camera est inutile : un motard
    # reste visible plusieurs dixiemes de seconde. Traiter une image sur 2
    # ou 3 suffit largement et supprime le retard qui fait saccader l'affichage.
    vid_stride: int = field(default_factory=lambda: _entier("PAS_IMAGES", 1))

    # --- Detection en deux temps ---
    # "direct"      : le modele casque analyse la frame entiere. Ne convient
    #                 que si le dataset d'entrainement contient de vraies
    #                 scenes annotees.
    # "deux-etapes" : un modele COCO localise personnes et motos, puis le
    #                 modele casque classe la zone tete de chaque motard.
    #                 Indispensable quand le dataset est fait de vignettes.
    mode: str = field(default_factory=lambda: _texte("MODE", "direct").lower())
    modele_personnes: str = field(
        default_factory=lambda: _texte("MODELE_PERSONNES", "yolo26n.pt")
    )
    proportion_tete: float = field(
        default_factory=lambda: _decimal("PROPORTION_TETE", 0.30)
    )
    # Part centrale de la largeur retenue pour la vignette de tete.
    # Baisser si les vignettes attrapent le motard voisin.
    largeur_tete: float = field(
        default_factory=lambda: _decimal("LARGEUR_TETE", 0.70)
    )
    # Seuil propre au classifieur casque. Distinct de SEUIL_CONFIANCE, qui
    # regle la detection : ici on veut etre severe pour eviter d'accuser
    # a tort quelqu'un qui porte un casque.
    seuil_casque: float = field(
        default_factory=lambda: _decimal("SEUIL_CASQUE", 0.50)
    )
    # Ecart minimal entre la meilleure classe et la seconde. Si le modele
    # hesite entre "avec" et "sans" casque, on prefere ne rien conclure.
    marge_decision: float = field(
        default_factory=lambda: _decimal("MARGE_DECISION", 0.15)
    )
    seuil_personne: float = field(
        default_factory=lambda: _decimal("SEUIL_PERSONNE", 0.35)
    )
    taille_vignette: int = field(
        default_factory=lambda: _entier("TAILLE_VIGNETTE", 224)
    )
    # Exiger qu'une moto soit detectee sous la personne. Desactiver pour une
    # demonstration en salle, ou l'on se filme sans moto.
    exiger_moto: bool = field(default_factory=lambda: _booleen("EXIGER_MOTO", True))
    classes_infraction: list[str] = field(default_factory=lambda: _liste("CLASSES_INFRACTION"))

    # --- Logique d'alerte ---
    frames_confirmation: int = field(default_factory=lambda: _entier("FRAMES_CONFIRMATION", 5))
    cooldown_individu: int = field(default_factory=lambda: _entier("COOLDOWN_PAR_INDIVIDU", 60))
    cooldown_global: int = field(default_factory=lambda: _entier("COOLDOWN_GLOBAL", 15))

    # --- Sorties ---
    dossier_captures: Path = field(
        default_factory=lambda: RACINE / _texte("DOSSIER_CAPTURES", "captures")
    )
    fichier_journal: Path = field(
        default_factory=lambda: RACINE / _texte("FICHIER_JOURNAL", "captures/journal_infractions.csv")
    )

    def chemin_modele(self) -> Path:
        """Résout le chemin du modèle (absolu ou relatif à la racine du projet)."""
        p = Path(self.modele)
        return p if p.is_absolute() else RACINE / p

    def verifier_email(self) -> list[str]:
        """Retourne la liste des problèmes de configuration email (vide = tout va bien)."""
        problemes = []
        if not self.email_expediteur or "@" not in self.email_expediteur:
            problemes.append("EMAIL_EXPEDITEUR manquant ou invalide dans .env")
        if not self.email_mot_de_passe:
            problemes.append("EMAIL_MOT_DE_PASSE manquant dans .env")
        elif len(self.email_mot_de_passe.replace(" ", "")) != 16:
            problemes.append(
                "EMAIL_MOT_DE_PASSE ne fait pas 16 caracteres : "
                "ce n'est probablement pas un mot de passe d'application Google"
            )
        if not self.email_destinataires:
            problemes.append("EMAIL_DESTINATAIRE manquant dans .env")
        return problemes

    def resume(self) -> str:
        """Affichage lisible de la configuration au démarrage."""
        dest = ", ".join(self.email_destinataires) or "(aucun)"
        mode = (
            f"  Mode              : deux etapes "
            f"({self.modele_personnes} -> zone tete -> modele casque)\n"
            if self.mode == "deux-etapes"
            else "  Mode              : direct (modele casque sur la frame entiere)\n"
        )
        return (
            mode
            + f"  Modele casque     : {self.chemin_modele()}\n"
            f"  Peripherique      : {self.device}\n"
            f"  Seuil confiance   : {self.seuil_confiance}\n"
            f"  Taille inference  : {self.imgsz} px\n"
            + (f"  Pas d'images      : 1 sur {self.vid_stride}\n"
               if self.vid_stride > 1 else "")
            + f"  Confirmation      : {self.frames_confirmation} frames consecutives\n"
            f"  Cooldown individu : {self.cooldown_individu} s\n"
            f"  Cooldown global   : {self.cooldown_global} s\n"
            f"  Email actif       : {'OUI' if self.email_actif else 'NON (mode test)'}\n"
            f"  Destinataires     : {dest}\n"
            f"  Captures          : {self.dossier_captures}"
        )
