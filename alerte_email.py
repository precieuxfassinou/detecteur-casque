"""
alerte_email.py
---------------
Envoi de l'email d'alerte avec la photo de l'infraction en pièce jointe.

Protocole : SMTP over SSL (port 465) vers Gmail.
Authentification : mot de passe d'application Google (16 caractères).

Ce module est volontairement indépendant de la partie vision :
il ne connaît rien à YOLO, il reçoit juste un chemin d'image et des métadonnées.
"""

from __future__ import annotations

import mimetypes
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

from config import Config

# ----------------------------------------------------------------------
# Gabarits du message
# ----------------------------------------------------------------------

SUJET = "[ALERTE] {nb} motocycliste{s} sans casque - {horodatage}"

CORPS_TEXTE = """\
ALERTE AUTOMATIQUE - SYSTEME DE DETECTION DU PORT DU CASQUE

{nb} infraction{s} au port du casque {verbe} d'etre detectee{s}.

  Date et heure    : {horodatage}
  Source video     : {source}
  Fichier preuve   : {fichier}

DETAIL DES INFRACTIONS
{liste_texte}

La photo annotee est jointe a ce message. Chaque cadre rouge entoure un
motocycliste identifie comme circulant sans casque.

--
Message genere automatiquement par le systeme de vision par ordinateur.
Projet Examen M1 GL - ISI - Ne pas repondre a cet email.
"""

CORPS_HTML = """\
<html>
  <body style="font-family: Arial, Helvetica, sans-serif; color:#222;">
    <div style="border-left:5px solid #d92b2b; padding:12px 18px; background:#fdf2f2;">
      <h2 style="margin:0 0 6px 0; color:#a01b1b;">
        Alerte : {nb} motocycliste{s} sans casque
      </h2>
      <p style="margin:0; font-size:13px; color:#666;">Detection automatique confirmee</p>
    </div>

    <table style="margin-top:18px; border-collapse:collapse; font-size:14px;">
      <tr><td style="padding:6px 14px 6px 0; color:#666;">Date et heure</td>
          <td style="padding:6px 0;"><b>{horodatage}</b></td></tr>
      <tr><td style="padding:6px 14px 6px 0; color:#666;">Source video</td>
          <td style="padding:6px 0;">{source}</td></tr>
      <tr><td style="padding:6px 14px 6px 0; color:#666;">Infractions</td>
          <td style="padding:6px 0;"><b>{nb}</b></td></tr>
      <tr><td style="padding:6px 14px 6px 0; color:#666;">Fichier preuve</td>
          <td style="padding:6px 0;"><code>{fichier}</code></td></tr>
    </table>

    <h3 style="margin:22px 0 8px 0; font-size:15px; color:#333;">Detail des infractions</h3>
    <table style="border-collapse:collapse; font-size:14px; min-width:340px;">
      <tr style="background:#f3f3f3;">
        <th style="text-align:left; padding:7px 14px; border:1px solid #ddd;">Identifiant</th>
        <th style="text-align:left; padding:7px 14px; border:1px solid #ddd;">Classe</th>
        <th style="text-align:left; padding:7px 14px; border:1px solid #ddd;">Confiance</th>
      </tr>
      {liste_html}
    </table>

    <p style="margin-top:18px; font-size:14px;">
      La photo annotee est jointe a ce message. Chaque cadre rouge entoure un
      motocycliste identifie comme circulant sans casque.
    </p>

    <hr style="border:none; border-top:1px solid #ddd; margin:22px 0 10px 0;">
    <p style="font-size:12px; color:#888;">
      Message genere automatiquement par le systeme de vision par ordinateur.<br>
      Projet Examen M1 GL - ISI - Ne pas repondre a cet email.
    </p>
  </body>
</html>
"""


# ----------------------------------------------------------------------
# Fonction principale
# ----------------------------------------------------------------------

def envoyer_alerte(
    cfg: Config,
    chemin_image: Path,
    horodatage: str,
    source: str,
    infractions: list[dict],
) -> tuple[bool, str]:
    """
    Envoie l'email d'alerte avec la photo en pièce jointe.

    `infractions` : liste de dictionnaires {id, confiance, nom}, un par
    motocycliste sans casque présent sur la photo. Une image de circulation
    en contient souvent plusieurs ; ils sont tous listés dans un seul message
    plutôt que de générer un email par personne.

    Retourne (succes, message) — ne lève jamais d'exception, pour ne pas
    interrompre la boucle de détection vidéo.
    """
    if not cfg.email_actif:
        return True, "Email desactive (EMAIL_ACTIF=false) : alerte simulee"

    problemes = cfg.verifier_email()
    if problemes:
        return False, "Configuration email invalide : " + " | ".join(problemes)

    chemin_image = Path(chemin_image)
    if not chemin_image.exists():
        return False, f"Image introuvable : {chemin_image}"

    if not infractions:
        return False, "Aucune infraction a signaler"

    nb = len(infractions)
    pluriel = "s" if nb > 1 else ""

    def _id(inf) -> str:
        """Un identifiant de suivi absent s'affiche '?' et non '-1'."""
        return f"#{inf['id']}" if inf["id"] >= 0 else "#?"

    liste_texte = "\n".join(
        f"  {i}. Identifiant {_id(inf):<6} classe {inf['nom']:<18} "
        f"confiance {inf['confiance']:.1%}"
        for i, inf in enumerate(infractions, 1)
    )

    liste_html = "".join(
        "<tr>"
        f"<td style='padding:7px 14px; border:1px solid #ddd;'>{_id(inf)}</td>"
        f"<td style='padding:7px 14px; border:1px solid #ddd;'>{inf['nom']}</td>"
        f"<td style='padding:7px 14px; border:1px solid #ddd;'><b>{inf['confiance']:.1%}</b></td>"
        "</tr>"
        for inf in infractions
    )

    donnees = {
        "horodatage": horodatage,
        "source": source,
        "fichier": chemin_image.name,
        "nb": nb,
        "s": pluriel,
        "verbe": "viennent" if nb > 1 else "vient",
        "liste_texte": liste_texte,
        "liste_html": liste_html,
    }

    # --- Construction du message ---
    message = EmailMessage()
    message["Subject"] = SUJET.format(**donnees)
    message["From"] = cfg.email_expediteur
    message["To"] = ", ".join(cfg.email_destinataires)
    message.set_content(CORPS_TEXTE.format(**donnees))
    message.add_alternative(CORPS_HTML.format(**donnees), subtype="html")

    # --- Pièce jointe (la photo de l'infraction) ---
    type_mime, _ = mimetypes.guess_type(chemin_image.name)
    principal, secondaire = (type_mime or "image/jpeg").split("/", 1)
    message.add_attachment(
        chemin_image.read_bytes(),
        maintype=principal,
        subtype=secondaire,
        filename=chemin_image.name,
    )

    # --- Envoi ---
    try:
        contexte = ssl.create_default_context()
        with smtplib.SMTP_SSL(cfg.smtp_serveur, cfg.smtp_port, context=contexte, timeout=30) as serveur:
            serveur.login(cfg.email_expediteur, cfg.email_mot_de_passe.replace(" ", ""))
            serveur.send_message(message)
        return True, f"Email envoye a {message['To']}"

    except smtplib.SMTPAuthenticationError:
        return False, (
            "Authentification refusee par Gmail. Verifie que la validation en 2 etapes "
            "est activee et que EMAIL_MOT_DE_PASSE est bien un mot de passe d'APPLICATION."
        )
    except (smtplib.SMTPException, OSError) as erreur:
        return False, f"Echec de l'envoi : {type(erreur).__name__} - {erreur}"


# ----------------------------------------------------------------------
# Test manuel : python alerte_email.py
# ----------------------------------------------------------------------

if __name__ == "__main__":
    import sys
    from datetime import datetime

    import numpy as np

    try:
        import cv2
    except ImportError:
        print("OpenCV requis pour le test. Fais : pip install opencv-python")
        sys.exit(1)

    cfg = Config()
    print("Test d'envoi d'email...\n")

    for probleme in cfg.verifier_email():
        print("  [!]", probleme)

    # Génère une image de test
    dossier = Path(cfg.dossier_captures)
    dossier.mkdir(parents=True, exist_ok=True)
    image = np.full((360, 640, 3), 40, dtype=np.uint8)
    cv2.rectangle(image, (60, 90), (280, 290), (0, 0, 220), 3)
    cv2.rectangle(image, (330, 110), (560, 290), (0, 0, 220), 3)
    cv2.putText(image, "TEST EMAIL", (150, 60), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 3)
    chemin = dossier / "test_email.jpg"
    cv2.imwrite(str(chemin), image)

    # On simule deux contrevenants sur la meme image : c'est le cas reel
    # d'une scene de circulation, et ca valide le rendu du tableau.
    succes, message = envoyer_alerte(
        cfg,
        chemin_image=chemin,
        horodatage=datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        source="test manuel",
        infractions=[
            {"id": 7, "confiance": 0.91, "nom": "Without Helmet"},
            {"id": 12, "confiance": 0.78, "nom": "Without Helmet"},
        ],
    )
    print(("\n[OK] " if succes else "\n[ECHEC] ") + message)
