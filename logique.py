"""
logique.py
----------
LOGIQUE METIER PURE — aucune dependance externe.

Ce module ne connait ni YOLO, ni OpenCV, ni le protocole SMTP.
Il contient les deux regles de decision du systeme :

  1. classer_noms()      : quelles classes du modele signifient "sans casque" ?
  2. PolitiqueAlerte     : quand a-t-on le droit de declencher une alerte ?

Cette separation permet de tester ces regles en une milliseconde,
sans GPU, sans modele et sans connexion internet (voir test_logique.py).
"""

from __future__ import annotations

# ----------------------------------------------------------------------
# 1. RECONNAISSANCE AUTOMATIQUE DES CLASSES DU MODELE
# ----------------------------------------------------------------------
# Les datasets publics de casques n'utilisent pas tous les memes noms de
# classes. On classe donc chaque nom dans l'une des 3 categories.

MOTS_INFRACTION = (
    "no-helmet", "no_helmet", "nohelmet", "no helmet",
    "without-helmet", "without_helmet", "without helmet", "without",
    "sans-casque", "sans casque", "sans",
    "unhelmeted", "bareheaded", "head",
)

MOTS_CONFORME = (
    "with-helmet", "with_helmet", "with helmet", "with",
    "avec-casque", "avec casque", "avec",
    "helmet", "casque", "helmeted",
)


def classer_noms(noms: dict[int, str], forcees: list[str]) -> tuple[set[int], set[int]]:
    """
    Repartit les indices de classes du modele en deux ensembles :
    (indices infraction = sans casque, indices conformes = avec casque).

    `forcees` permet de court-circuiter l'heuristique via le fichier .env
    ou l'option --classes-infraction.
    """
    infraction: set[int] = set()
    conforme: set[int] = set()

    forcees_min = [f.lower() for f in forcees]

    for idx, nom in noms.items():
        nom_min = str(nom).lower().strip()

        if forcees_min:
            if any(f in nom_min or nom_min in f for f in forcees_min):
                infraction.add(idx)
            elif any(m in nom_min for m in MOTS_CONFORME):
                conforme.add(idx)
            continue

        # ATTENTION : on teste "infraction" EN PREMIER, car "without helmet"
        # contient aussi le mot "helmet".
        if any(m in nom_min for m in MOTS_INFRACTION):
            infraction.add(idx)
        elif any(m in nom_min for m in MOTS_CONFORME):
            conforme.add(idx)
        # sinon : classe ignoree (ex. "motorcycle", "license plate", "person")

    return infraction, conforme


# ----------------------------------------------------------------------
# 2. GEOMETRIE DE LA DETECTION EN DEUX TEMPS
# ----------------------------------------------------------------------
# Les datasets publics de casques sont souvent des vignettes recadrees sur
# la tete : le modele entraine dessus sait dire "casque / pas de casque",
# mais pas localiser une tete dans une scene de circulation.
#
# On procede donc en deux temps, comme le prevoit le sujet :
#   1. un modele COCO generique localise les personnes et les motos ;
#   2. on decoupe la zone tete de chaque motard ;
#   3. le modele casque classe cette vignette.
#
# Les fonctions ci-dessous ne font que de la geometrie : aucune dependance,
# donc entierement testables.


def aire(boite: tuple[int, int, int, int]) -> int:
    """Aire d'une boite (x1, y1, x2, y2). Zero si la boite est degeneree."""
    x1, y1, x2, y2 = boite
    return max(0, x2 - x1) * max(0, y2 - y1)


def intersection(a: tuple, b: tuple) -> int:
    """Aire commune a deux boites."""
    x1 = max(a[0], b[0])
    y1 = max(a[1], b[1])
    x2 = min(a[2], b[2])
    y2 = min(a[3], b[3])
    return aire((x1, y1, x2, y2))


def taux_recouvrement(boite: tuple, reference: tuple) -> float:
    """
    Part de `boite` qui se trouve a l'interieur de `reference`.

    On n'utilise pas l'IoU classique : une personne est bien plus petite
    qu'une voiture ou plus grande qu'une moto, l'IoU serait toujours faible.
    Ce qui nous interesse, c'est "quelle proportion de la personne chevauche
    la moto", d'ou ce rapport asymetrique.
    """
    a = aire(boite)
    return intersection(boite, reference) / a if a else 0.0


def boite_tete(
    personne: tuple[int, int, int, int],
    proportion: float = 0.30,
    largeur_relative: float = 0.70,
) -> tuple[int, int, int, int]:
    """
    Extrait la zone tete a partir de la boite d'une personne.

    Deux reglages, et le second est le plus important en circulation dense :

      `proportion`       part HAUTE de la boite retenue (0.30 = 30%) ;
      `largeur_relative` part CENTRALE de la largeur (0.70 = 70%).

    Une tete est nettement plus etroite que des epaules. Prendre toute la
    largeur de la personne — a plus forte raison en l'elargissant — fait
    entrer la tete du motard voisin dans la vignette. Le classifieur voit
    alors deux tetes et repond au hasard. On recentre donc horizontalement.
    """
    x1, y1, x2, y2 = personne
    largeur = max(1, x2 - x1)
    hauteur = max(1, y2 - y1)

    centre_x = (x1 + x2) // 2
    demi = max(1, int(largeur * largeur_relative / 2))

    return (
        centre_x - demi,
        y1,
        centre_x + demi,
        y1 + max(1, int(hauteur * proportion)),
    )


def rogner_dans_image(
    boite: tuple[int, int, int, int],
    largeur_image: int,
    hauteur_image: int,
) -> tuple[int, int, int, int]:
    """Ramene une boite a l'interieur de l'image (les marges peuvent deborder)."""
    x1, y1, x2, y2 = boite
    return (
        max(0, min(x1, largeur_image - 1)),
        max(0, min(y1, hauteur_image - 1)),
        max(1, min(x2, largeur_image)),
        max(1, min(y2, hauteur_image)),
    )


def selectionner_motards(
    personnes: list[tuple],
    motos: list[tuple],
    seuil: float = 0.10,
) -> list[int]:
    """
    Parmi les personnes detectees, retourne les indices de celles qui sont
    sur un deux-roues.

    Sans ce filtre, tous les pietons du trottoir seraient verbalises.
    Si aucune moto n'est detectee, la liste est vide : mieux vaut manquer
    une infraction que verbaliser un passant.
    """
    if not motos:
        return []

    retenus = []
    for i, personne in enumerate(personnes):
        if any(taux_recouvrement(personne, moto) >= seuil for moto in motos):
            retenus.append(i)
    return retenus


# ----------------------------------------------------------------------
# 3. POLITIQUE D'ALERTE (le mecanisme anti-spam)
# ----------------------------------------------------------------------

class PolitiqueAlerte:
    """
    Decide s'il faut declencher une alerte pour un motocycliste donne.

    Trois garde-fous cumules :
      - confirmation temporelle : N frames consecutives en infraction ;
      - cooldown par individu   : un seul email par identifiant de suivi / X s ;
      - cooldown global         : un seul email toutes motos confondues / Y s.
    """

    def __init__(
        self,
        frames_confirmation: int = 5,
        cooldown_individu: int = 60,
        cooldown_global: int = 15,
    ) -> None:
        self.frames_confirmation = frames_confirmation
        self.cooldown_individu = cooldown_individu
        self.cooldown_global = cooldown_global

        self.compteur_confirmation: dict[int, int] = {}   # frames consecutives
        self.derniere_alerte: dict[int, float] = {}       # horodatage par individu
        self.derniere_vue: dict[int, float] = {}          # pour nettoyer la memoire
        self.derniere_alerte_globale: float = 0.0

    # ---------- Interrogation ----------

    def peut_alerter(self, track_id: int, maintenant: float) -> bool:
        """Verifie les deux cooldowns (sans rien modifier)."""
        if maintenant - self.derniere_alerte_globale < self.cooldown_global:
            return False
        precedente = self.derniere_alerte.get(track_id, 0.0)
        return maintenant - precedente >= self.cooldown_individu

    def est_confirmee(self, track_id: int) -> bool:
        """L'infraction a-t-elle ete vue assez de fois d'affilee ?"""
        return self.compteur_confirmation.get(track_id, 0) >= self.frames_confirmation

    # ---------- Mise a jour ----------

    def signaler(self, track_id: int, infraction: bool, maintenant: float) -> bool:
        """
        A appeler pour CHAQUE detection de CHAQUE frame.
        Retourne True si, et seulement si, une alerte doit partir maintenant.
        """
        self.derniere_vue[track_id] = maintenant

        if not infraction:
            self.compteur_confirmation[track_id] = 0
            return False

        self.compteur_confirmation[track_id] = self.compteur_confirmation.get(track_id, 0) + 1

        if not self.est_confirmee(track_id):
            return False
        if not self.peut_alerter(track_id, maintenant):
            return False

        self.enregistrer_alerte(track_id, maintenant)
        return True

    def evaluer_groupe(
        self,
        observations: list[tuple[int, bool]],
        maintenant: float,
    ) -> list[int]:
        """
        Evalue TOUTES les detections d'une meme frame en un seul appel.

        Pourquoi ce n'est pas signaler() en boucle : sur une image contenant
        trois motards sans casque, signaler() autoriserait le premier puis
        armerait le cooldown global, qui bloquerait les deux autres. Le
        systeme signalerait une infraction au lieu de trois.

        Ici, les contrevenants confirmes de la frame partent ENSEMBLE dans
        une seule alerte : un email, une photo, N infractions listees.

        `observations` : liste de (track_id, est_en_infraction) pour toutes
        les detections de la frame, infractions ET conformes.

        Retourne les identifiants a inclure dans l'alerte (liste vide sinon).
        """
        confirmes: list[int] = []

        for track_id, infraction in observations:
            self.derniere_vue[track_id] = maintenant

            if not infraction:
                self.compteur_confirmation[track_id] = 0
                continue

            self.compteur_confirmation[track_id] = (
                self.compteur_confirmation.get(track_id, 0) + 1
            )
            if self.est_confirmee(track_id):
                confirmes.append(track_id)

        if not confirmes:
            return []

        # Cooldown global : une seule salve d'alertes par periode.
        if maintenant - self.derniere_alerte_globale < self.cooldown_global:
            return []

        # Cooldown individuel : on ecarte ceux deja signales recemment.
        retenus = [
            t for t in confirmes
            if maintenant - self.derniere_alerte.get(t, 0.0) >= self.cooldown_individu
        ]
        if not retenus:
            return []

        for t in retenus:
            self.derniere_alerte[t] = maintenant
        self.derniere_alerte_globale = maintenant

        return retenus

    def enregistrer_alerte(self, track_id: int, maintenant: float) -> None:
        """Marque qu'une alerte vient de partir (arme les deux cooldowns)."""
        self.derniere_alerte[track_id] = maintenant
        self.derniere_alerte_globale = maintenant

    def reinitialiser(self) -> None:
        """
        Oublie tout l'historique.

        A appeler ENTRE DEUX VIDEOS : le tracker repart de l'identifiant 1
        a chaque nouvelle source. Sans cette remise a zero, le motard #3 de
        la deuxieme video heriterait du cooldown du motard #3 de la premiere,
        et son infraction passerait a la trappe.
        """
        self.compteur_confirmation.clear()
        self.derniere_alerte.clear()
        self.derniere_vue.clear()
        self.derniere_alerte_globale = 0.0

    def nettoyer(self, maintenant: float, duree: int = 300) -> int:
        """
        Oublie les identifiants disparus depuis plus de `duree` secondes.
        Evite que les dictionnaires grossissent indefiniment sur un flux 24/7.
        Retourne le nombre d'identifiants oublies.
        """
        perimes = [i for i, t in self.derniere_vue.items() if maintenant - t > duree]
        for i in perimes:
            self.derniere_vue.pop(i, None)
            self.compteur_confirmation.pop(i, None)
            self.derniere_alerte.pop(i, None)
        return len(perimes)
