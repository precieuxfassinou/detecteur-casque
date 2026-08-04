"""
detection.py
------------
SYSTEME DE DETECTION DE MOTOCYCLISTE SANS CASQUE AVEC ALERTE EMAIL
Projet Examen - Vision par Ordinateur - M1 GL - ISI

Pipeline complet :
    flux video -> YOLO (+ tracking ByteTrack) -> confirmation temporelle
    -> capture annotee -> email avec piece jointe -> cooldown anti-spam

Lancement :
    python detection.py --source videos/demo.mp4
    python detection.py --source videos              (TOUTES les videos du dossier)
    python detection.py --source a.mp4 b.mp4 c.mp4   (plusieurs fichiers d'affilee)
    python detection.py --source 0                   (webcam)
    python detection.py --source rtsp://ip/stream    (camera IP)

Touches pendant l'execution :
    q ou ECHAP  : quitter
    p           : pause / reprise
    e           : forcer une alerte immediate (utile en soutenance)
"""

from __future__ import annotations

import argparse
import csv
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import cv2

from alerte_email import envoyer_alerte
from config import RACINE, Config
from logique import (
    PolitiqueAlerte,
    boite_tete,
    classer_noms,
    rogner_dans_image,
    selectionner_motards,
)

# ----------------------------------------------------------------------
# 1. CONSTANTES D'AFFICHAGE
# ----------------------------------------------------------------------
# La logique metier (reconnaissance des classes, anti-spam) vit dans
# logique.py : ce module-ci ne s'occupe que de la vision et de l'affichage.

# Couleurs BGR (OpenCV)
ROUGE = (0, 0, 220)
VERT = (0, 170, 0)
GRIS = (140, 140, 140)
BLANC = (255, 255, 255)
NOIR = (0, 0, 0)


# ----------------------------------------------------------------------
# 2. LE DETECTEUR
# ----------------------------------------------------------------------

class DetecteurCasque:
    """Encapsule tout le systeme : modele, suivi, alertes, journalisation."""

    def __init__(self, cfg: Config, afficher: bool = True, enregistrer_video: bool = False):
        self.cfg = cfg
        self.afficher = afficher
        self.enregistrer_video = enregistrer_video
        self.deux_etapes = cfg.mode == "deux-etapes"

        # --- Regles de decision (confirmation + double cooldown) ---
        # Toute la logique anti-spam est deleguee a logique.PolitiqueAlerte,
        # ce qui la rend testable sans GPU ni modele.
        self.politique = PolitiqueAlerte(
            frames_confirmation=cfg.frames_confirmation,
            cooldown_individu=cfg.cooldown_individu,
            cooldown_global=cfg.cooldown_global,
        )

        # --- Statistiques ---
        self.nb_alertes = 0            # nombre d'emails declenches
        self.nb_infractions = 0        # nombre de contrevenants (>= nb_alertes)
        self.nb_sources_en_echec = 0   # cameras injoignables
        self.nb_emails_ok = 0
        self.nb_emails_ko = 0
        self.nb_frames = 0

        self.verrou_journal = threading.Lock()
        self.enregistreur = None
        self.envois_en_cours: list[threading.Thread] = []

        self._preparer_dossiers()
        self._charger_modele()

    # ---------------- Initialisation ----------------

    def _preparer_dossiers(self) -> None:
        self.cfg.dossier_captures.mkdir(parents=True, exist_ok=True)
        self.cfg.fichier_journal.parent.mkdir(parents=True, exist_ok=True)
        if not self.cfg.fichier_journal.exists():
            with open(self.cfg.fichier_journal, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(
                    ["horodatage", "id_suivi", "classe", "confiance",
                     "fichier_photo", "source", "email"]
                )

    def _charger_modele(self) -> None:
        from ultralytics import YOLO  # import tardif : demarrage plus rapide

        chemin = self.cfg.chemin_modele()

        # Cas special : un nom de modele officiel (yolo26n.pt, yolo11n.pt...) est
        # telecharge automatiquement par Ultralytics. Utile pour tester le
        # pipeline complet avant d'avoir entraine le modele casque.
        nom_brut = Path(self.cfg.modele).name
        officiel = nom_brut.startswith(("yolo", "rtdetr")) and nom_brut.endswith(".pt")

        if not chemin.exists() and not officiel:
            print(f"\n[ERREUR] Modele introuvable : {chemin}")
            print("         Place tes poids entraines (best.pt) a cet emplacement,")
            print("         ou modifie la ligne MODELE=... dans le fichier .env.")
            print("         Voir README section 3.\n")
            sys.exit(1)

        cible = str(chemin) if chemin.exists() else nom_brut
        print(f"Chargement du modele : {cible} ...")
        self.modele = YOLO(cible)
        self.noms = self.modele.names

        self.idx_infraction, self.idx_conforme = classer_noms(
            self.noms, self.cfg.classes_infraction
        )

        print("Classes du modele :")
        for idx, nom in self.noms.items():
            if idx in self.idx_infraction:
                etiquette = "-> INFRACTION (sans casque)"
            elif idx in self.idx_conforme:
                etiquette = "-> conforme (avec casque)"
            else:
                etiquette = "   (ignoree)"
            print(f"   [{idx}] {nom:<28} {etiquette}")

        if not self.idx_infraction:
            print("\n[ERREUR] Aucune classe 'sans casque' reconnue dans ce modele.")
            print("         Renseigne CLASSES_INFRACTION=... dans le fichier .env")
            print("         avec le nom exact de la classe (ex: CLASSES_INFRACTION=head).\n")
            sys.exit(1)

        # --- Mode deux etapes : on charge en plus un modele COCO generique ---
        if self.deux_etapes:
            self.modele_casque = self.modele          # devient le classifieur
            self.noms_casque = self.noms

            print(f"\nChargement du localisateur : {self.cfg.modele_personnes} ...")
            self.modele = YOLO(self.cfg.modele_personnes)
            self.noms = self.modele.names

            # Indices COCO : 0 = person, 3 = motorcycle
            self.idx_personne = {
                i for i, n in self.noms.items() if str(n).lower() == "person"
            }
            self.idx_moto = {
                i for i, n in self.noms.items()
                if str(n).lower() in ("motorcycle", "motorbike", "bicycle")
            }

            if not self.idx_personne:
                print("\n[ERREUR] Le modele localisateur ne connait pas la classe 'person'.")
                print("         Utilise un modele COCO standard (yolo26n.pt).\n")
                sys.exit(1)

            print(f"   Localisation : personnes {sorted(self.idx_personne)} "
                  f"+ deux-roues {sorted(self.idx_moto)}")
            print("   Classification de la zone tete : modele casque ci-dessus")
            if not self.cfg.exiger_moto:
                print("   [ATTENTION] EXIGER_MOTO=false : les pietons seront analyses aussi")

    # ---------------- Etape 2 : classification de la zone tete ----------------

    def _classer_tetes(self, image, personnes: list[dict]) -> None:
        """
        Pour chaque personne detectee, decoupe la zone tete et la soumet au
        modele casque. Enrichit chaque dictionnaire sur place.

        Le modele casque a ete entraine sur des vignettes de tetes : c'est
        precisement l'usage pour lequel il est competent.
        """
        if not personnes:
            return

        hauteur, largeur = image.shape[:2]
        vignettes, valides = [], []

        for det in personnes:
            tete = rogner_dans_image(
                boite_tete(det["boite_personne"], self.cfg.proportion_tete),
                largeur, hauteur,
            )
            x1, y1, x2, y2 = tete
            if x2 - x1 < 8 or y2 - y1 < 8:      # trop petit pour etre exploitable
                continue
            det["boite"] = tete
            vignettes.append(image[y1:y2, x1:x2])
            valides.append(det)

        if not vignettes:
            return

        resultats = self.modele_casque.predict(
            vignettes,
            imgsz=self.cfg.taille_vignette,
            conf=0.05,          # seuil bas : le tri se fait ensuite sur la classe
            device=self.cfg.device,
            verbose=False,
        )

        for det, res in zip(valides, resultats):
            boites = res.boxes
            if boites is None or len(boites) == 0:
                continue

            # On ne retient que les classes casque / sans casque (on ignore
            # la plaque d'immatriculation), et on garde la plus confiante.
            meilleur, meilleure_conf = None, 0.0
            for cls, conf in zip(boites.cls.int().cpu().tolist(),
                                 boites.conf.cpu().tolist()):
                if cls in self.idx_infraction or cls in self.idx_conforme:
                    if conf > meilleure_conf:
                        meilleur, meilleure_conf = cls, conf

            if meilleur is None or meilleure_conf < self.cfg.seuil_confiance:
                continue

            det["classe"] = meilleur
            det["nom"] = str(self.noms_casque.get(meilleur, meilleur))
            det["confiance"] = float(meilleure_conf)
            det["infraction"] = meilleur in self.idx_infraction
            det["conforme"] = meilleur in self.idx_conforme

    # ---------------- Dessin ----------------

    @staticmethod
    def _etiquette(image, texte: str, x: int, y: int, couleur) -> None:
        """Dessine un texte sur un fond plein, lisible sur n'importe quelle image."""
        police, echelle, epaisseur = cv2.FONT_HERSHEY_SIMPLEX, 0.55, 1
        (largeur, hauteur), base = cv2.getTextSize(texte, police, echelle, epaisseur)
        y = max(y, hauteur + 6)
        cv2.rectangle(image, (x, y - hauteur - 6), (x + largeur + 8, y + base - 2), couleur, -1)
        cv2.putText(image, texte, (x + 4, y - 3), police, echelle, BLANC, epaisseur, cv2.LINE_AA)

    def _annoter(self, image, detections: list[dict]) -> None:
        """
        Trace les cadres : rouge = sans casque, vert = avec casque.

        En mode deux etapes, on dessine DEUX rectangles par motard : un trait
        fin autour de la personne (ce que le modele COCO a localise) et un
        trait epais autour de la zone tete (ce que le modele casque a classe).
        Le jury voit ainsi les deux niveaux de raisonnement.
        """
        for det in detections:
            infraction = det["infraction"]
            couleur = ROUGE if infraction else (VERT if det["conforme"] else GRIS)

            personne = det.get("boite_personne")
            if personne is not None:
                px1, py1, px2, py2 = personne
                cv2.rectangle(image, (px1, py1), (px2, py2), couleur, 1)

            x1, y1, x2, y2 = det["boite"]
            cv2.rectangle(image, (x1, y1), (x2, y2), couleur, 3 if infraction else 2)

            prefixe = "SANS CASQUE" if infraction else det["nom"]
            suivi = f"#{det['id']} " if det["id"] is not None else ""
            self._etiquette(image, f"{suivi}{prefixe} {det['confiance']:.0%}", x1, y1, couleur)

    def _bandeau(self, image, fps: float, en_pause: bool) -> None:
        """Bandeau d'information en haut de la fenetre."""
        h, w = image.shape[:2]
        cv2.rectangle(image, (0, 0), (w, 34), NOIR, -1)
        texte = (f"FPS {fps:5.1f}  |  Frames {self.nb_frames}  |  "
                 f"Infractions {self.nb_infractions}  |  "
                 f"Alertes {self.nb_alertes}  |  Emails OK {self.nb_emails_ok}"
                 f"{'  |  KO ' + str(self.nb_emails_ko) if self.nb_emails_ko else ''}"
                 f"{'  |  PAUSE' if en_pause else ''}")
        cv2.putText(image, texte, (10, 23), cv2.FONT_HERSHEY_SIMPLEX, 0.55, BLANC, 1, cv2.LINE_AA)

    # ---------------- Alerte ----------------

    def _declencher_alerte(self, image, contrevenants: list[dict], source: str) -> None:
        """
        Emet UNE alerte pour TOUS les contrevenants confirmes de la frame.

        Une image de circulation contient souvent plusieurs motards sans
        casque simultanement. Envoyer un email par personne saturerait la
        boite du destinataire ; n'en signaler qu'un seul ferait disparaitre
        les autres du rapport. On envoie donc un seul message qui les liste.
        """
        if not contrevenants:
            return

        self.nb_alertes += 1
        self.nb_infractions += len(contrevenants)

        horodatage_fichier = datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
        horodatage_lisible = datetime.now().strftime("%d/%m/%Y %H:%M:%S")

        ids = [d["id"] if d["id"] is not None else -1 for d in contrevenants]
        suffixe = f"id{ids[0]}" if len(ids) == 1 else f"{len(ids)}infractions"
        chemin = self.cfg.dossier_captures / f"infraction_{horodatage_fichier}_{suffixe}.jpg"

        # On sauvegarde l'image DEJA annotee (cadres rouges visibles sur la preuve)
        cv2.imwrite(str(chemin), image, [cv2.IMWRITE_JPEG_QUALITY, 92])

        # Un identifiant absent (tracker qui perd la trace une frame) doit
        # s'afficher proprement, pas "#None" dans un rapport officiel.
        detail = ", ".join(
            f"#{i if i >= 0 else '?'} ({d['confiance']:.0%})"
            for i, d in zip(ids, contrevenants)
        )
        pluriel = "s" if len(contrevenants) > 1 else ""
        print(f"\n[ALERTE #{self.nb_alertes}] {horodatage_lisible} - "
              f"{len(contrevenants)} infraction{pluriel} : {detail}")
        print(f"              -> {chemin.name}")

        # L'envoi part dans un thread : la video ne se fige pas pendant le SMTP.
        # On garde une reference pour pouvoir l'attendre a la fermeture, sinon
        # un email encore en vol serait perdu quand le programme se termine.
        fil = threading.Thread(
            target=self._envoyer_et_journaliser,
            args=(chemin, horodatage_lisible, source, contrevenants),
            daemon=True,
        )
        fil.start()
        self.envois_en_cours.append(fil)
        self.envois_en_cours = [f for f in self.envois_en_cours if f.is_alive()]

    def _envoyer_et_journaliser(self, chemin, horodatage, source, contrevenants) -> None:
        infractions = [
            {
                "id": d["id"] if d["id"] is not None else -1,
                "confiance": d["confiance"],
                "nom": d["nom"],
            }
            for d in contrevenants
        ]

        succes, message = envoyer_alerte(
            self.cfg,
            chemin_image=chemin,
            horodatage=horodatage,
            source=source,
            infractions=infractions,
        )
        if succes:
            self.nb_emails_ok += 1
            print(f"           [EMAIL OK] {message}")
        else:
            self.nb_emails_ko += 1
            print(f"           [EMAIL ECHEC] {message}")

        # Une ligne de journal PAR contrevenant : le CSV reste exploitable
        # meme quand plusieurs infractions partagent le meme email.
        with self.verrou_journal:
            with open(self.cfg.fichier_journal, "a", newline="", encoding="utf-8") as f:
                ecrivain = csv.writer(f)
                for inf in infractions:
                    ecrivain.writerow([
                        horodatage, inf["id"], inf["nom"], f"{inf['confiance']:.4f}",
                        chemin.name, source, "envoye" if succes else f"echec: {message}",
                    ])

    # ---------------- Boucle principale ----------------

    def executer_toutes(self, sources: list) -> None:
        """
        Traite les sources l'une apres l'autre.

        Entre deux videos, la politique d'alerte est remise a zero : le
        tracker recommence a numeroter a 1, donc conserver l'historique
        ferait passer le motard #3 de la video suivante pour un recidiviste.
        """
        print("\n" + "=" * 66)
        print(" DETECTION EN COURS  -  'q' quitter | 'p' pause | 'e' alerte forcee")
        print("=" * 66)

        try:
            for numero, source in enumerate(sources, 1):
                if len(sources) > 1:
                    print(f"\n--- SOURCE {numero}/{len(sources)} : {source}")
                    if numero > 1:
                        self.politique.reinitialiser()
                if not self.executer(source):
                    print("\nArret demande : les sources restantes sont ignorees.")
                    break
        finally:
            self._terminer()

    def executer(self, source) -> bool:
        """
        Traite UNE source jusqu'au bout.
        Retourne False si l'utilisateur a demande l'arret ('q', ECHAP, Ctrl+C).
        """
        frames_avant = self.nb_frames
        alertes_avant = self.nb_alertes
        infractions_avant = self.nb_infractions

        # model.track() gere seul la lecture video ET l'attribution d'un
        # identifiant stable a chaque objet d'une frame a l'autre (ByteTrack).
        flux = self.modele.track(
            source=source,
            stream=True,          # generateur : traitement frame par frame
            persist=True,         # conserve les identifiants entre les frames
            tracker="bytetrack.yaml",
            conf=self.cfg.seuil_confiance,
            iou=0.5,
            imgsz=self.cfg.imgsz,
            vid_stride=self.cfg.vid_stride,
            device=self.cfg.device,
            verbose=False,
        )

        debut = time.time()
        en_pause = False
        alerte_forcee = False
        arret_demande = False

        try:
            for resultat in flux:
                image = resultat.orig_img.copy()
                self.nb_frames += 1
                maintenant = time.time()

                detections = self._extraire(resultat)
                if self.deux_etapes:
                    self._classer_tetes(image, detections)
                    # On ne garde que les motards effectivement classes :
                    # une tete illisible ne doit pas peser dans la decision.
                    detections = [d for d in detections
                                  if d["infraction"] or d["conforme"]]
                self._annoter(image, detections)

                # Toute la frame est evaluee d'un bloc : si trois motards sans
                # casque apparaissent ensemble, ils partent dans UNE alerte qui
                # les liste tous les trois, au lieu d'une alerte pour le premier
                # et rien pour les deux autres.
                observations = [
                    (det["id"] if det["id"] is not None else -1, det["infraction"])
                    for det in detections
                ]
                ids_a_signaler = self.politique.evaluer_groupe(observations, maintenant)

                contrevenants = [
                    det for det in detections
                    if (det["id"] if det["id"] is not None else -1) in ids_a_signaler
                ]

                if alerte_forcee:
                    contrevenants = [d for d in detections if d["infraction"]]
                    alerte_forcee = False

                if contrevenants:
                    self._declencher_alerte(image, contrevenants, source)

                if self.nb_frames % 300 == 0:
                    self.politique.nettoyer(maintenant)

                fps = self.nb_frames / max(maintenant - debut, 1e-6)

                if self.enregistrer_video:
                    self._ecrire_video(image)

                if self.afficher:
                    self._bandeau(image, fps, en_pause)
                    cv2.imshow("Detection casque - Projet M1 GL", image)

                    touche = cv2.waitKey(1 if not en_pause else 200) & 0xFF
                    if touche in (ord("q"), 27):
                        arret_demande = True
                        break
                    if touche == ord("p"):
                        en_pause = not en_pause
                    if touche == ord("e"):
                        alerte_forcee = True
                        print("\n[MANUEL] Alerte forcee demandee (touche 'e')")

        except KeyboardInterrupt:
            print("\nInterruption clavier.")
            arret_demande = True

        except Exception as erreur:  # noqa: BLE001
            # Filet volontairement large : les bibliotheques de flux levent
            # des exceptions maison (pytubefix, ffmpeg, drivers camera) qu'on
            # ne peut pas enumerer. Une source defaillante ne doit jamais
            # faire tomber la surveillance des autres cameras.
            #
            # On distingue les deux cas pour ne pas masquer un vrai bug :
            #   - aucune frame lue  -> la source n'a pas pu s'ouvrir ;
            #   - frames deja lues  -> incident pendant le traitement, plus grave.
            frames_lues = self.nb_frames - frames_avant
            self.nb_sources_en_echec += 1

            if frames_lues == 0:
                print(f"\n[SOURCE INDISPONIBLE] {source}")
                print(f"    {type(erreur).__name__} : {str(erreur).splitlines()[0][:160]}")
                if isinstance(source, str) and "://" in source:
                    print("    Verifie que l'URL est valide et toujours en ligne,")
                    print("    que la camera est allumee et le port accessible.")
            else:
                print(f"\n[INTERRUPTION] {source} apres {frames_lues} frames")
                print(f"    {type(erreur).__name__} : {str(erreur).splitlines()[0][:160]}")
                print("    Le flux s'est coupe ou une erreur est survenue en cours "
                      "de traitement.")

        # Chaque video peut avoir sa propre resolution : on ferme l'enregistreur
        # pour qu'un nouveau fichier soit cree a la source suivante.
        if self.enregistreur is not None:
            self.enregistreur.release()
            self.enregistreur = None

        print(f"    ({self.nb_frames - frames_avant} frames analysees, "
              f"{self.nb_infractions - infractions_avant} infraction(s) en "
              f"{self.nb_alertes - alertes_avant} alerte(s) sur cette source)")

        return not arret_demande

    def _extraire(self, resultat) -> list[dict]:
        """Convertit la sortie brute d'Ultralytics en liste de dictionnaires lisibles."""
        brutes = []
        boites = resultat.boxes
        if boites is None or len(boites) == 0:
            return brutes

        ids = boites.id.int().cpu().tolist() if boites.id is not None else [None] * len(boites)

        for coords, cls, conf, tid in zip(
            boites.xyxy.cpu().numpy(),
            boites.cls.int().cpu().tolist(),
            boites.conf.cpu().tolist(),
            ids,
        ):
            x1, y1, x2, y2 = (int(v) for v in coords)
            brutes.append({
                "boite": (x1, y1, x2, y2),
                "classe": cls,
                "nom": str(self.noms.get(cls, cls)),
                "confiance": float(conf),
                "id": tid,
                "infraction": cls in self.idx_infraction,
                "conforme": cls in self.idx_conforme,
            })

        if not self.deux_etapes:
            return brutes

        # --- Etape 1 : trier ce que le modele COCO a trouve ---
        personnes = [
            d for d in brutes
            if d["classe"] in self.idx_personne
            and d["confiance"] >= self.cfg.seuil_personne
        ]
        motos = [d for d in brutes if d["classe"] in self.idx_moto]

        if self.cfg.exiger_moto:
            indices = selectionner_motards(
                [d["boite"] for d in personnes],
                [d["boite"] for d in motos],
            )
            personnes = [personnes[i] for i in indices]

        # La boite de la personne sert au decoupage ET a l'affichage ;
        # "boite" sera remplacee par la zone tete a l'etape 2.
        for d in personnes:
            d["boite_personne"] = d["boite"]
            d["infraction"] = False
            d["conforme"] = False
            d["nom"] = "motard (non classe)"
            d["confiance"] = 0.0

        return personnes

    def _ecrire_video(self, image) -> None:
        if self.enregistreur is None:
            h, w = image.shape[:2]
            chemin = self.cfg.dossier_captures / f"sortie_{datetime.now():%Y%m%d_%H%M%S}.mp4"
            self.enregistreur = cv2.VideoWriter(
                str(chemin), cv2.VideoWriter_fourcc(*"mp4v"), 25.0, (w, h)
            )
            print(f"Enregistrement de la video annotee : {chemin.name}")
        self.enregistreur.write(image)

    def _terminer(self) -> None:
        if self.enregistreur is not None:
            self.enregistreur.release()
        cv2.destroyAllWindows()

        # On ATTEND les envois encore en vol au lieu de dormir au hasard :
        # un SMTP prend 2 a 4 s, une attente fixe perdait le dernier email.
        restants = [f for f in self.envois_en_cours if f.is_alive()]
        if restants:
            print(f"\nAttente de {len(restants)} email(s) en cours d'envoi...")
            for fil in restants:
                fil.join(timeout=20)

        print("\n" + "=" * 66)
        print(" RESUME DE LA SESSION")
        print("=" * 66)
        print(f"  Frames analysees : {self.nb_frames}")
        print(f"  Infractions      : {self.nb_infractions}")
        print(f"  Alertes emises   : {self.nb_alertes} "
              f"(une alerte peut regrouper plusieurs contrevenants)")
        print(f"  Emails envoyes   : {self.nb_emails_ok}")
        if self.nb_emails_ko:
            print(f"  Emails en echec  : {self.nb_emails_ko}")
        if self.nb_sources_en_echec:
            print(f"  Sources injoignables : {self.nb_sources_en_echec}")
        print(f"  Photos preuves   : {self.cfg.dossier_captures}")
        print(f"  Journal CSV      : {self.cfg.fichier_journal}")
        print("=" * 66 + "\n")


# ----------------------------------------------------------------------
# 3. POINT D'ENTREE
# ----------------------------------------------------------------------

def analyser_arguments() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Detection de motocycliste sans casque avec alerte email.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    p.add_argument("--source", nargs="+", default=["videos/demo.mp4"],
                   help="Une ou plusieurs sources : fichiers video, un DOSSIER "
                        "(toutes ses videos seront traitees), '0' pour la webcam, "
                        "ou une URL RTSP")
    p.add_argument("--modele", help="Chemin des poids YOLO (remplace la valeur du .env)")
    p.add_argument("--conf", type=float, help="Seuil de confiance (remplace le .env)")
    p.add_argument("--mode", choices=("direct", "deux-etapes"),
                   help="'deux-etapes' : un modele COCO localise les motards, "
                        "puis le modele casque classe leur zone tete. A utiliser "
                        "quand le modele casque a ete entraine sur des vignettes.")
    p.add_argument("--sans-moto", action="store_true",
                   help="En mode deux etapes, analyser aussi les personnes qui ne "
                        "sont pas sur un deux-roues (demonstration en salle)")
    p.add_argument("--stride", type=int,
                   help="Ne traiter qu'une image sur N (1 = toutes). Passer a 2 ou 3 "
                        "sur un flux en direct qui saccade.")
    p.add_argument("--imgsz", type=int,
                   help="Resolution d'analyse (640 par defaut). Monter a 1280 sur "
                        "une scene large ou les motards sont petits et lointains")
    p.add_argument("--device", help="'0' pour le GPU, 'cpu' pour le processeur")
    p.add_argument("--classes-infraction", dest="classes_infraction",
                   help="Force les classes traitees comme infraction (separees par des virgules). "
                        "Sert a tester le pipeline complet avec un modele COCO, "
                        "ex: --modele yolo26n.pt --classes-infraction person")
    p.add_argument("--sans-email", action="store_true",
                   help="Mode test : detecte et capture, mais n'envoie aucun email")
    p.add_argument("--sans-affichage", action="store_true",
                   help="Ne pas ouvrir la fenetre video (mode serveur)")
    p.add_argument("--enregistrer", action="store_true",
                   help="Enregistrer la video annotee dans le dossier captures")
    return p.parse_args()


EXTENSIONS_VIDEO = (".mp4", ".avi", ".mov", ".mkv", ".webm")


def resoudre_sources(bruts: list[str]) -> list:
    """
    Transforme les arguments --source en liste de sources exploitables.

      "0"            -> 0 (webcam, doit etre un entier pour OpenCV)
      "videos"       -> toutes les videos du dossier, triees par nom
      "demo.mp4"     -> chemin absolu si le fichier est trouve dans le projet
      "rtsp://..."   -> laisse tel quel
    """
    sources: list = []

    for brut in bruts:
        if brut.isdigit():
            sources.append(int(brut))
            continue

        if "://" in brut:          # RTSP, HTTP... : ne surtout pas passer par Path
            sources.append(brut)
            continue

        chemin = Path(brut)
        if not chemin.is_absolute() and not chemin.exists():
            candidat = RACINE / brut
            if candidat.exists():
                chemin = candidat

        if chemin.is_dir():
            trouvees = sorted(
                f for f in chemin.iterdir()
                if f.suffix.lower() in EXTENSIONS_VIDEO
            )
            if not trouvees:
                print(f"[ATTENTION] Aucune video dans le dossier : {chemin}")
            sources.extend(str(f) for f in trouvees)
        else:
            sources.append(str(chemin) if chemin.exists() else brut)

    return sources


def main() -> None:
    args = analyser_arguments()
    cfg = Config()

    if args.modele:
        cfg.modele = args.modele
    if args.conf is not None:
        cfg.seuil_confiance = args.conf
    if args.imgsz is not None:
        cfg.imgsz = args.imgsz
    if args.stride is not None:
        cfg.vid_stride = max(1, args.stride)
    if args.mode:
        cfg.mode = args.mode
    if args.sans_moto:
        cfg.exiger_moto = False
    if args.device:
        cfg.device = args.device
    if args.sans_email:
        cfg.email_actif = False
    if args.classes_infraction:
        cfg.classes_infraction = [c.strip() for c in args.classes_infraction.split(",") if c.strip()]
        print(f"[MODE TEST] Classes forcees comme infraction : {cfg.classes_infraction}")

    sources = resoudre_sources(args.source)
    if not sources:
        print("\n[ERREUR] Aucune source exploitable.")
        print("         Verifie le chemin passe a --source.\n")
        sys.exit(1)

    print("\n" + "=" * 66)
    print(" SYSTEME DE DETECTION DE MOTOCYCLISTE SANS CASQUE")
    print(" Projet Examen - Vision par Ordinateur - M1 GL - ISI")
    print("=" * 66)
    print(cfg.resume())
    if len(sources) == 1:
        print(f"  Source            : {sources[0]}")
    else:
        print(f"  Sources           : {len(sources)} a traiter")
        for i, s in enumerate(sources, 1):
            print(f"     {i:>2}. {Path(str(s)).name if not isinstance(s, int) else s}")
    print("=" * 66 + "\n")

    if cfg.email_actif:
        for probleme in cfg.verifier_email():
            print(f"[ATTENTION] {probleme}")

    detecteur = DetecteurCasque(
        cfg,
        afficher=not args.sans_affichage,
        enregistrer_video=args.enregistrer,
    )
    detecteur.executer_toutes(sources)


if __name__ == "__main__":
    main()
