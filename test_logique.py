"""
test_logique.py
---------------
Tests unitaires de la logique metier.

AUCUNE dependance : ni GPU, ni modele, ni internet, ni meme OpenCV.
Ce fichier ne teste que logique.py, qui est du Python pur.
Tu peux donc le lancer AVANT toute installation :

    python test_logique.py

Ce qui est verifie :
  1. la reconnaissance automatique des classes du dataset ;
  2. le mecanisme anti-spam (confirmation temporelle + double cooldown) ;
  3. le nettoyage memoire pour un fonctionnement 24 h/24.
"""

from __future__ import annotations

import unittest

from logique import (
    PolitiqueAlerte,
    boite_tete,
    classer_noms,
    rogner_dans_image,
    selectionner_motards,
    taux_recouvrement,
)


class TestGeometrieDeuxEtapes(unittest.TestCase):
    """Le decoupage de la zone tete et le filtrage des pietons."""

    def test_zone_tete_en_haut_et_centree(self):
        # personne de 100x300 : tete = 30% du haut, 70% central de la largeur
        tete = boite_tete((100, 200, 200, 500), proportion=0.30, largeur_relative=0.70)
        x1, y1, x2, y2 = tete
        self.assertEqual(y1, 200)                 # part du sommet de la personne
        self.assertEqual(y2, 200 + 90)            # 30% de 300
        self.assertEqual(x1, 150 - 35)            # centre 150, demi-largeur 35
        self.assertEqual(x2, 150 + 35)
        self.assertEqual(x2 - x1, 70)             # 70% de 100

    def test_la_vignette_n_empiete_pas_sur_le_voisin(self):
        """
        Le defaut corrige : en circulation dense, une vignette prenant toute
        la largeur de la personne attrapait la tete du motard d'a cote.
        """
        motard = (100, 0, 200, 300)
        voisin = (205, 0, 305, 300)               # colle a droite

        tete = boite_tete(motard)
        self.assertLess(tete[2], voisin[0])       # la vignette s'arrete avant le voisin

    def test_zone_tete_reste_dans_l_image(self):
        # personne collee au bord gauche : la marge deborderait
        tete = boite_tete((5, 0, 55, 200))
        rognee = rogner_dans_image(tete, largeur_image=640, hauteur_image=480)
        self.assertGreaterEqual(rognee[0], 0)
        self.assertGreaterEqual(rognee[1], 0)
        self.assertLessEqual(rognee[2], 640)
        self.assertLessEqual(rognee[3], 480)

    def test_recouvrement_asymetrique(self):
        petite = (10, 10, 20, 20)      # aire 100
        grande = (0, 0, 100, 100)
        self.assertEqual(taux_recouvrement(petite, grande), 1.0)   # entierement dedans
        self.assertLess(taux_recouvrement(grande, petite), 0.05)   # l'inverse est faible

    def test_le_pieton_du_trottoir_est_ecarte(self):
        motard = (100, 100, 160, 300)
        pieton = (500, 100, 560, 300)
        moto = (95, 220, 175, 340)     # sous le motard

        retenus = selectionner_motards([motard, pieton], [moto])
        self.assertEqual(retenus, [0])

    def test_aucune_moto_aucun_motard(self):
        """Sans deux-roues detecte, on prefere ne rien signaler que verbaliser un passant."""
        self.assertEqual(selectionner_motards([(0, 0, 50, 100)], []), [])


class TestReconnaissanceClasses(unittest.TestCase):
    """Le systeme doit s'adapter aux noms de classes de n'importe quel dataset."""

    def verifier(self, noms, attendu_infraction, attendu_conforme, forcees=()):
        infraction, conforme = classer_noms(noms, list(forcees))
        self.assertEqual({noms[i] for i in infraction}, set(attendu_infraction))
        self.assertEqual({noms[i] for i in conforme}, set(attendu_conforme))

    def test_helmet_no_helmet(self):
        self.verifier({0: "helmet", 1: "no-helmet"}, {"no-helmet"}, {"helmet"})

    def test_with_without_et_plaque(self):
        # "Without Helmet" contient le mot "Helmet" : le piege classique.
        self.verifier(
            {0: "With Helmet", 1: "Without Helmet", 2: "license plate"},
            {"Without Helmet"}, {"With Helmet"},
        )

    def test_rider_prefixe(self):
        self.verifier(
            {0: "rider-with-helmet", 1: "rider-without-helmet", 2: "motorcycle"},
            {"rider-without-helmet"}, {"rider-with-helmet"},
        )

    def test_head_vaut_sans_casque(self):
        self.verifier({0: "helmet", 1: "head"}, {"head"}, {"helmet"})

    def test_noms_francais(self):
        self.verifier({0: "avec casque", 1: "sans casque"}, {"sans casque"}, {"avec casque"})

    def test_forcage_manuel(self):
        # Dataset aux noms exotiques : on force via CLASSES_INFRACTION dans .env
        # ou via l'option --classes-infraction en ligne de commande.
        self.verifier({0: "classe_A", 1: "classe_B"}, {"classe_B"}, set(), forcees=["classe_B"])

    def test_underscore_with_without(self):
        # Convention du modele public utilise (classes separees par underscore).
        self.verifier(
            {0: "with_helmet", 1: "without_helmet"},
            {"without_helmet"}, {"with_helmet"},
        )

    def test_mode_demo_avec_modele_coco(self):
        # Test du pipeline avant d'avoir le modele casque : on force "person".
        coco = {0: "person", 1: "bicycle", 3: "motorcycle"}
        self.verifier(coco, {"person"}, set(), forcees=["person"])


class TestConfirmationTemporelle(unittest.TestCase):
    """Une infraction n'est retenue qu'apres N frames consecutives."""

    def test_pas_d_alerte_avant_le_seuil(self):
        p = PolitiqueAlerte(frames_confirmation=5)
        for frame in range(4):
            self.assertFalse(p.signaler(track_id=1, infraction=True, maintenant=1000.0 + frame))
        # 5e frame consecutive : l'alerte part
        self.assertTrue(p.signaler(track_id=1, infraction=True, maintenant=1004.0))

    def test_compteur_remis_a_zero_si_casque_detecte(self):
        p = PolitiqueAlerte(frames_confirmation=5)
        for frame in range(3):
            p.signaler(1, True, 1000.0 + frame)
        # une frame ou le motard est vu AVEC casque : le compteur repart de zero
        p.signaler(1, False, 1003.0)
        self.assertEqual(p.compteur_confirmation[1], 0)
        for frame in range(4):
            self.assertFalse(p.signaler(1, True, 1004.0 + frame))
        self.assertTrue(p.signaler(1, True, 1008.0))

    def test_une_seule_alerte_sur_une_longue_sequence(self):
        # 200 frames d'affilee en infraction ne doivent produire qu'UNE alerte
        p = PolitiqueAlerte(frames_confirmation=5, cooldown_individu=60, cooldown_global=15)
        alertes = sum(p.signaler(1, True, 1000.0 + i * 0.03) for i in range(200))
        self.assertEqual(alertes, 1)


class TestAntiSpam(unittest.TestCase):
    """Le double cooldown doit empecher les rafales d'emails."""

    def test_premiere_alerte_autorisee(self):
        p = PolitiqueAlerte()
        self.assertTrue(p.peut_alerter(track_id=1, maintenant=1000.0))

    def test_meme_individu_bloque_pendant_le_cooldown(self):
        p = PolitiqueAlerte(cooldown_individu=60)
        p.enregistrer_alerte(1, 1000.0)
        self.assertFalse(p.peut_alerter(1, 1030.0))   # 30 s : trop tot
        self.assertTrue(p.peut_alerter(1, 1061.0))    # 61 s : autorise

    def test_autre_individu_bloque_par_le_cooldown_global(self):
        p = PolitiqueAlerte(cooldown_individu=60, cooldown_global=15)
        p.enregistrer_alerte(1, 1000.0)
        self.assertFalse(p.peut_alerter(2, 1005.0))   # autre moto, mais 5 s : trop tot
        self.assertTrue(p.peut_alerter(2, 1020.0))    # 20 s : autorise

    def test_deux_motards_simultanes(self):
        """Deux contrevenants en meme temps : deux alertes, espacees."""
        p = PolitiqueAlerte(frames_confirmation=2, cooldown_individu=60, cooldown_global=15)
        for t in (0.0, 0.1):
            p.signaler(1, True, 1000.0 + t)
            p.signaler(2, True, 1000.0 + t)
        # le motard 1 a declenche ; le motard 2 est retenu par le cooldown global
        self.assertTrue(p.derniere_alerte.get(1))
        self.assertNotIn(2, p.derniere_alerte)
        # 20 secondes plus tard, le motard 2 peut alerter a son tour
        self.assertTrue(p.signaler(2, True, 1020.0))


class TestAlerteGroupee(unittest.TestCase):
    """Plusieurs contrevenants sur la meme image = une alerte qui les liste tous."""

    def test_trois_motards_dans_une_seule_alerte(self):
        p = PolitiqueAlerte(frames_confirmation=2, cooldown_individu=60, cooldown_global=15)
        frame = [(1, True), (2, True), (3, True)]

        self.assertEqual(p.evaluer_groupe(frame, 1000.0), [])      # 1re frame : pas confirme
        self.assertEqual(sorted(p.evaluer_groupe(frame, 1000.1)), [1, 2, 3])

    def test_les_conformes_ne_sont_pas_signales(self):
        p = PolitiqueAlerte(frames_confirmation=2, cooldown_individu=60, cooldown_global=15)
        frame = [(1, True), (2, False), (3, True)]   # le motard 2 porte un casque

        p.evaluer_groupe(frame, 1000.0)
        self.assertEqual(sorted(p.evaluer_groupe(frame, 1000.1)), [1, 3])

    def test_c_est_bien_ce_que_signaler_en_boucle_ratait(self):
        """
        Demonstration du defaut corrige.

        Avec signaler() appele en boucle, le premier contrevenant arme le
        cooldown global et masque les deux autres : une infraction signalee
        au lieu de trois.
        """
        ancien = PolitiqueAlerte(frames_confirmation=2, cooldown_individu=60, cooldown_global=15)
        for t in (1000.0, 1000.1):
            resultats = [ancien.signaler(i, True, t) for i in (1, 2, 3)]
        self.assertEqual(sum(resultats), 1)          # un seul passe

        nouveau = PolitiqueAlerte(frames_confirmation=2, cooldown_individu=60, cooldown_global=15)
        frame = [(1, True), (2, True), (3, True)]
        nouveau.evaluer_groupe(frame, 1000.0)
        self.assertEqual(len(nouveau.evaluer_groupe(frame, 1000.1)), 3)   # les trois passent

    def test_cooldown_global_entre_deux_groupes(self):
        p = PolitiqueAlerte(frames_confirmation=1, cooldown_individu=60, cooldown_global=15)

        self.assertEqual(sorted(p.evaluer_groupe([(1, True), (2, True)], 1000.0)), [1, 2])
        # 5 s plus tard, deux nouveaux motards : bloques par le cooldown global
        self.assertEqual(p.evaluer_groupe([(3, True), (4, True)], 1005.0), [])
        # 20 s plus tard : autorises
        self.assertEqual(sorted(p.evaluer_groupe([(3, True), (4, True)], 1020.0)), [3, 4])

    def test_un_recidiviste_est_ecarte_du_groupe(self):
        p = PolitiqueAlerte(frames_confirmation=1, cooldown_individu=60, cooldown_global=5)

        self.assertEqual(p.evaluer_groupe([(1, True)], 1000.0), [1])
        # 10 s plus tard : le motard 1 est encore en cooldown, le 2 est nouveau
        self.assertEqual(p.evaluer_groupe([(1, True), (2, True)], 1010.0), [2])

    def test_frame_sans_infraction(self):
        p = PolitiqueAlerte(frames_confirmation=1)
        self.assertEqual(p.evaluer_groupe([(1, False), (2, False)], 1000.0), [])
        self.assertEqual(p.evaluer_groupe([], 1000.0), [])


class TestPlusieursVideos(unittest.TestCase):
    """Traiter plusieurs fichiers d'affilee ne doit pas melanger les identifiants."""

    def test_reinitialisation_entre_deux_videos(self):
        p = PolitiqueAlerte(frames_confirmation=2, cooldown_individu=60, cooldown_global=15)

        # Video A : le motard #3 est verbalise
        self.assertFalse(p.signaler(3, True, 1000.0))
        self.assertTrue(p.signaler(3, True, 1000.1))

        # Video B : le tracker repart de 1, un AUTRE motard porte aussi le #3.
        # Sans reinitialisation, il serait bloque par le cooldown du precedent.
        p.reinitialiser()
        self.assertFalse(p.signaler(3, True, 1002.0))
        self.assertTrue(p.signaler(3, True, 1002.1))

    def test_sans_reinitialisation_l_alerte_serait_perdue(self):
        """Demontre le bug que reinitialiser() evite."""
        p = PolitiqueAlerte(frames_confirmation=2, cooldown_individu=60, cooldown_global=15)
        p.signaler(3, True, 1000.0)
        p.signaler(3, True, 1000.1)          # alerte pour le motard #3 de la video A
        # on enchaine la video B SANS reinitialiser :
        self.assertFalse(p.signaler(3, True, 1002.0))
        self.assertFalse(p.signaler(3, True, 1002.1))   # alerte perdue


class TestNettoyageMemoire(unittest.TestCase):
    """Sur un flux 24 h/24, les dictionnaires ne doivent pas grossir sans fin."""

    def test_oubli_des_identifiants_disparus(self):
        p = PolitiqueAlerte()
        p.signaler(1, True, 100.0)     # vu il y a longtemps
        p.signaler(2, True, 900.0)     # vu recemment
        oublies = p.nettoyer(maintenant=1000.0, duree=300)
        self.assertEqual(oublies, 1)
        self.assertNotIn(1, p.derniere_vue)
        self.assertIn(2, p.derniere_vue)


if __name__ == "__main__":
    unittest.main(verbosity=2)
