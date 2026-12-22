#!/usr/bin/env python3
"""Vérifie la page générée avant de la publier: refuse une page qui a perdu une bonne partie de ses résultats.

Usage:  python3 scripts/verifier.py                          compare docs/index.html à la version du dernier commit
        python3 scripts/verifier.py --reference HEAD^1       ... à celle d'un autre commit
        python3 scripts/verifier.py --essai /tmp/essai.html  écrit aussi une page d'essai: gabarit actuel + données de docs/index.html

Pourquoi: quand resultatsendirect.org ne répond pas, collecte.py saute la source et génère quand même une page, sans la saison
courante. Code de sortie: 0 si la page est publiable, 1 sinon.
"""
import argparse, collections, json, os, re, subprocess, sys

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # racine du dépôt (scripts/ est un cran plus bas)
PAGE = 'docs/index.html'
PERTE_MAX = 0.10   # part des compétitions (par saison et par type de piste) ou des patineurs qui peut disparaître sans alerte
TYPES = {'CP': 'courte piste', 'LP': 'longue piste'}


def lire_donnees(html):
    """Données (const DATA=...) d'une page générée par collecte.py."""
    debut = html.index('const DATA=') + len('const DATA=')
    return json.JSONDecoder().raw_decode(html[debut:].removeprefix('/*DATA*/'))[0]


def comptes(donnees):
    """{description: nombre} de ce qui ne doit pas diminuer d'une publication à l'autre."""
    c = collections.Counter(f"compétitions {e['saison']}, {TYPES.get(e['type'], e['type'])}" for e in donnees['events'])
    c['patineurs'] = len(donnees['skaters'])
    return c


def pertes(avant, apres):
    """Liste des baisses trop fortes entre deux séries de comptes."""
    return [f'{quoi}: {n} -> {apres[quoi]}' for quoi, n in sorted(avant.items()) if apres[quoi] < n * (1 - PERTE_MAX)]


def page_du_commit(ref):
    r = subprocess.run(['git', '-C', RACINE, 'show', f'{ref}:{PAGE}'], capture_output=True)
    return r.stdout.decode('utf-8') if r.returncode == 0 else None


def main():
    ap = argparse.ArgumentParser(description='Vérifie la page générée avant de la publier.')
    ap.add_argument('--reference', default='HEAD', metavar='COMMIT', help='commit auquel comparer la page (défaut: HEAD)')
    ap.add_argument('--essai', metavar='FICHIER', help="écrit une page d'essai: gabarit actuel + données de la page")
    a = ap.parse_args()

    with open(os.path.join(RACINE, PAGE), encoding='utf-8') as f:
        donnees = lire_donnees(f.read())
    apres = comptes(donnees)
    for quoi, n in sorted(apres.items()):
        print(f'{quoi}: {n}')
    if not donnees['events'] or not donnees['skaters']:
        sys.exit('Page refusée: aucune compétition ou aucun patineur.')

    if a.essai:
        with open(os.path.join(RACINE, 'scripts', 'modele.html'), encoding='utf-8') as f:
            modele = f.read()
        texte = json.dumps(donnees, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
        page, n = re.subn(r'/\*DATA\*/.*?/\*FIN\*/', lambda _: texte, modele, count=1, flags=re.S)
        if not n:
            sys.exit('Marqueurs /*DATA*/.../*FIN*/ introuvables dans scripts/modele.html')
        with open(a.essai, 'w', encoding='utf-8') as f:
            f.write(page)

    ancienne = page_du_commit(a.reference)
    if ancienne is None:
        print(f'({PAGE} absent de {a.reference}: pas de comparaison.)')
        return
    baisses = pertes(comptes(lire_donnees(ancienne)), apres)
    if baisses:
        sys.exit(f'Page refusée: des résultats ont disparu par rapport à {a.reference} (source en panne?).\n  ' + '\n  '.join(baisses))
    print('Page publiable.')


if __name__ == '__main__':
    main()
