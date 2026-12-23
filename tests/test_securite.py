"""Données hostiles: ce qu'un site source piraté pourrait envoyer ne doit ni s'exécuter dans la page, ni la casser.

Usage:  python3 -m unittest discover -s tests
"""
import contextlib, io, json, os, sys, unittest
from unittest import mock

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(RACINE, 'scripts'))
import collecte, verifier

PIEGE = '<img src=x onerror="alert(1)">'


def donnees(rang=1, pdf='https://media.publicationsports.com/767/x', nom='Test, Zoé'):
    return {'events': [{'code': 'a', 'pdf': pdf}], 'videos': {}, 'galeries': {},
            'skaters': [{'n': nom, 'e': {'a': {'r': [['1A', '500 m', 'Finale', rang, '50.00', 0, None]], 'cat': None}}}]}


class Liens(unittest.TestCase):
    def test_liens(self):
        for u in ('https://www.youtube.com/watch?v=x', 'https://youtu.be/x', 'https://a.pixieset.com/b/'):
            self.assertTrue(verifier.lien_permis(u), u)
        for u in ('javascript:alert(1)//publicationsports.com/767/', 'file:///publicationsports.com/767/x', 'http://youtu.be/x',
                  'https://youtube.com.exemple.net/', 'https://fauxyoutube.com/', 'https://youtube.com@exemple.net/', '', None):
            self.assertFalse(verifier.lien_permis(u), u)

    def test_page_pvq(self):
        p = collecte._Liens()
        p.feed('<h2>2025-2026 - Résultats</h2><a href="javascript:alert(1)//publicationsports.com/767/">x</a>'
               '<a href="https://media.publicationsports.com/767/abc">y</a>')
        self.assertEqual([l['t'] for l in p.liens], ['y'])

    def test_telechargement_https_seulement(self):
        with self.assertRaises(ValueError): collecte.telecharger('file:///etc/passwd', {}, 1)


class LonguePiste(unittest.TestCase):
    def lire(self, rang):
        coureur = {'stCoureurGénéral': {'sNomComplet': 'Test, Zoé', 'sEquipe': 'VQC', 'sCategorie': 'X'}, 'sAnnotation': '',
                   'sCourse': '1A', 'nPositionFinale': rang, 'duFinal': 50000}
        def fetch(url, *_):
            if url.endswith('getEvents'): return json.dumps({'list': ['Coupe_jeunesse_2026-11-15']})
            return json.dumps(['500F'] if 'getEventDistances' in url else {'rDistance': 500, 'tabCoureurs': [coureur]})
        lignes = []
        with mock.patch.object(collecte, 'fetch', fetch), contextlib.redirect_stderr(io.StringIO()):
            collecte.lire_lp('', False, [], lignes)
        return [l[6][3] for l in lignes]

    def test_rang(self):
        self.assertEqual(self.lire(3), [3])
        self.assertEqual(self.lire(None), [None])
        self.assertEqual(self.lire(PIEGE), [])


class Page(unittest.TestCase):
    def test_dangers(self):
        self.assertEqual(verifier.dangers(donnees()), [])
        self.assertTrue(verifier.dangers(donnees(rang=PIEGE)))
        self.assertTrue(verifier.dangers(donnees(pdf='javascript:alert(1)')))

    def test_hors_moteurs_de_recherche(self):
        with open(os.path.join(RACINE, 'scripts', 'modele.html'), encoding='utf-8') as f:
            self.assertIn('<meta name="robots" content="noindex">', f.read())

    def test_script_intact(self):
        with open(os.path.join(RACINE, 'scripts', 'modele.html'), encoding='utf-8') as f: modele = f.read()
        d = donnees(nom='<!--<script></script>')
        page = verifier.generer_page(modele, d)
        self.assertEqual(page.count('<script>'), modele.count('<script>'))
        self.assertEqual(page.count('</script>'), modele.count('</script>'))
        self.assertEqual(verifier.lire_donnees(page), d)
        self.assertIn("script-src 'sha256-", page)


if __name__ == '__main__': unittest.main()
