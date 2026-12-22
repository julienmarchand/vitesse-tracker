#!/usr/bin/env python3
"""Vérifie la page générée avant de la publier: refuse une page qui a perdu une bonne partie de ses résultats.

Usage:  python3 scripts/verifier.py                          compare docs/index.html à la version du dernier commit
        python3 scripts/verifier.py --reference HEAD^1       ... à celle d'un autre commit
        python3 scripts/verifier.py --essai /tmp/essai.html  écrit aussi une page d'essai: gabarit actuel + données de docs/index.html
        python3 scripts/verifier.py --forcer                 accepte les résultats disparus (mais jamais des données dangereuses)

Pourquoi: quand resultatsendirect.org ne répond pas, collecte.py saute la source et génère quand même une page, sans la saison
courante. Refuse aussi des données dangereuses (lien vers un site inattendu, texte à la place d'un nombre): elles viennent
d'autres sites, qui peuvent être piratés. Code de sortie: 0 si la page est publiable, 1 sinon.
"""
import argparse, base64, collections, hashlib, json, os, re, subprocess, sys, urllib.parse

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # racine du dépôt (scripts/ est un cran plus bas)
PAGE = 'docs/index.html'
PERTE_MAX = 0.10   # part des compétitions (par saison et par type de piste) ou des patineurs qui peut disparaître sans alerte
TYPES = {'CP': 'courte piste', 'LP': 'longue piste'}


def lire_donnees(html):
    """Données (const DATA=...) d'une page générée par collecte.py."""
    debut = html.index('const DATA=') + len('const DATA=')
    return json.JSONDecoder().raw_decode(html[debut:].removeprefix('/*DATA*/'))[0]


HOTES = ('youtube.com', 'youtu.be', 'pixieset.com', 'publicationsports.com')   # seuls sites (et leurs sous-domaines) vers lesquels la page mène


def lien_permis(url):
    """Vrai pour une adresse https d'un des sites attendus. Écarte javascript:, file:, http: et les autres sites."""
    try:
        u = urllib.parse.urlsplit(url)
        return u.scheme == 'https' and any(u.netloc == h or u.netloc.endswith('.' + h) for h in HOTES)
    except (ValueError, TypeError, AttributeError):
        return False


def dangers(donnees):
    """Liste des données qui n'ont pas la forme attendue: liens et nombres. Les textes, eux, sont échappés par la page."""
    nombre = lambda x: x is None or type(x) in (int, float)
    liens = [x['u'] for groupe in ('videos', 'galeries') for l in donnees.get(groupe, {}).values() for x in l]
    liens += [e['pdf'] for e in donnees['events'] if 'pdf' in e]
    d = [f'lien refusé: {u!r:.120}' for u in liens if not lien_permis(u)]
    for p in donnees['skaters']:
        for code, e in p['e'].items():
            for r in e['r']:
                if not nombre(r[3]) or not nombre(r[5]):
                    d.append(f"rang ou points invalides: {p['n']!r:.60}, {code!r:.60}")
            if e.get('cat') and not nombre(e['cat'][1]):
                d.append(f"classement invalide: {p['n']!r:.60}, {code!r:.60}")
    return d


def generer_page(modele, donnees):
    """Gabarit + données -> page. `<` est encodé pour qu'aucun texte ne puisse fermer ou casser la balise <script>. La politique CSP
    n'autorise que les scripts de la page, reconnus à leur empreinte: un script injecté ne s'exécute pas."""
    texte = json.dumps(donnees, ensure_ascii=False, separators=(',', ':')).replace('<', '\\u003c')
    page, n = re.subn(r'/\*DATA\*/.*?/\*FIN\*/', lambda _: texte, modele, count=1, flags=re.S)
    if not n:
        sys.exit('Marqueurs /*DATA*/.../*FIN*/ introuvables dans le gabarit')
    empreintes = ' '.join("'sha256-" + base64.b64encode(hashlib.sha256(s.encode('utf-8')).digest()).decode() + "'"
                          for s in re.findall(r'<script>(.*?)</script>', page, flags=re.S))
    csp = (f"default-src 'none'; script-src {empreintes}; style-src 'unsafe-inline'; img-src 'self' data:; "
           "base-uri 'none'; form-action 'none'")
    if '<!--CSP-->' not in page:
        sys.exit('Marqueur <!--CSP--> introuvable dans le gabarit')
    return page.replace('<!--CSP-->', f'<meta http-equiv="Content-Security-Policy" content="{csp}">', 1)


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
    ap.add_argument('--forcer', action='store_true', help='accepte une page qui a perdu des résultats')
    a = ap.parse_args()

    with open(os.path.join(RACINE, PAGE), encoding='utf-8') as f:
        donnees = lire_donnees(f.read())
    apres = comptes(donnees)
    for quoi, n in sorted(apres.items()):
        print(f'{quoi}: {n}')
    if not donnees['events'] or not donnees['skaters']:
        sys.exit('Page refusée: aucune compétition ou aucun patineur.')
    problemes = dangers(donnees)
    if problemes:
        sys.exit(f'Page refusée: {len(problemes)} données dangereuses.\n  ' + '\n  '.join(problemes[:20]))

    if a.essai:
        with open(os.path.join(RACINE, 'scripts', 'modele.html'), encoding='utf-8') as f:
            modele = f.read()
        page = generer_page(modele, donnees)
        with open(a.essai, 'w', encoding='utf-8') as f:
            f.write(page)

    ancienne = page_du_commit(a.reference)
    if ancienne is None:
        print(f'({PAGE} absent de {a.reference}: pas de comparaison.)')
        return
    baisses = pertes(comptes(lire_donnees(ancienne)), apres)
    if baisses and a.forcer:
        print('Résultats disparus, acceptés (--forcer):\n  ' + '\n  '.join(baisses))
    elif baisses:
        sys.exit(f'Page refusée: des résultats ont disparu par rapport à {a.reference} (source en panne?).\n  ' + '\n  '.join(baisses))
    print('Page publiable.')


if __name__ == '__main__':
    main()
