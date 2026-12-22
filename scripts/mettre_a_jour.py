#!/usr/bin/env python3
"""Met tout le site à jour (résultats, vidéos, départs des courses) en une seule commande.

Usage:  python3 scripts/mettre_a_jour.py                   résultats + départs des nouvelles vidéos, puis régénère docs/index.html
        python3 scripts/mettre_a_jour.py --sans-chronos    résultats seulement (aucune dépendance vidéo)
        python3 scripts/mettre_a_jour.py --video ID        (re)traite une seule vidéo YouTube
        python3 scripts/mettre_a_jour.py --publier         en plus: commit et push de la mise à jour
Options:  --cookies chrome   cookies YouTube locaux, passés à chronos.py (cette étape ne roule qu'en local: YouTube bloque GitHub)
          --tout             toutes les compétitions, pas seulement le périmètre

Étapes:
  1. collecte.py    télécharge les résultats et les vidéos, écrit docs/index.html
  2. chronos.py     repère le départ de chaque course dans les nouvelles vidéos (yt-dlp, ffmpeg, tesseract)
  3. collecte.py    intègre les départs (liens ▶) dans docs/index.html, à partir du cache de l'étape 1
  4. verifier.py    (--publier seulement) refuse une page qui a perdu des résultats (source en panne)
  5. git            (--publier seulement) commit et push de docs/ et data/

Si les outils vidéo manquent, l'étape 2 est sautée et le reste se fait quand même. Sans --publier, rien n'est commit.
Aucune dépendance Python à installer. Exemple de sortie: python3 scripts/mettre_a_jour.py --publier
"""
import argparse, os, shutil, subprocess, sys

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # racine du dépôt (scripts/ est un cran plus bas)
SCRIPTS = os.path.join(RACINE, 'scripts')
OUTILS_VIDEO = ['yt-dlp', 'ffmpeg', 'tesseract']                       # requis par chronos.py
FICHIERS_PUBLIES = ['docs/index.html', 'data/videos_vus.json', 'data/galeries.json', 'data/chronos.json', 'data/pdf_non_lus.txt']


def etape(titre, script, *args):
    """Lance un script de scripts/ avec le même Python. Renvoie son code de sortie."""
    print(f'\n=== {titre}', flush=True)
    return subprocess.run([sys.executable, os.path.join(SCRIPTS, script), *args], cwd=RACINE).returncode


def git(*args):
    return subprocess.run(['git', '-C', RACINE, *args], capture_output=True, text=True)


def publier():
    """Commit et push des fichiers publiés, avec l'auteur configuré dans git (votre compte local)."""
    print('\n=== Publication (git)', flush=True)
    if git('rev-parse', '--is-inside-work-tree').returncode:
        sys.exit('Pas un dépôt git: publication impossible.')
    git('add', '--', *[f for f in FICHIERS_PUBLIES if os.path.exists(os.path.join(RACINE, f))])
    if git('diff', '--cached', '--quiet').returncode == 0:
        print('Rien de nouveau à publier.')
        return 0
    r = git('commit', '-m', 'Mise à jour du site')
    if r.returncode:
        sys.exit(f'Commit impossible:\n{r.stderr}')
    p = git('push', 'origin', 'HEAD')
    if p.returncode:
        sys.exit(f'Push impossible (le commit est local, il reste à pousser):\n{p.stderr}')
    print('Mise à jour publiée (commit et push).')
    return 0


def main():
    ap = argparse.ArgumentParser(description='Met à jour tout le site de patinage de vitesse en une commande.')
    ap.add_argument('--sans-chronos', action='store_true', help="ne pas repérer les départs dans les vidéos")
    ap.add_argument('--video', metavar='ID', help='(re)traiter une seule vidéo YouTube plutôt que les nouvelles')
    ap.add_argument('--cookies', metavar='NAVIGATEUR', help='cookies YouTube, ex. chrome (pour chronos.py)')
    ap.add_argument('--tout', action='store_true', help='toutes les compétitions, pas seulement le périmètre')
    ap.add_argument('--publier', action='store_true', help='commit et push après la mise à jour')
    a = ap.parse_args()
    options = ['--tout'] if a.tout else []

    # 1. Résultats: sans cette étape, rien à mettre à jour
    if etape('Résultats et page du site', 'collecte.py', *options) != 0:
        sys.exit('\nÉchec de la collecte: site non mis à jour.')

    # 2 et 3. Départs des courses dans les vidéos, puis page régénérée avec les liens ▶
    echec_video = False
    if not a.sans_chronos:
        manquants = [o for o in OUTILS_VIDEO if not shutil.which(o)]
        if manquants:
            print(f'\n(Départs des courses sautés, outils absents: {", ".join(manquants)}.)')
        else:
            args = [a.video] if a.video else ['--nouveaux']
            if a.cookies:
                args += ['--cookies', a.cookies]
            echec_video = etape('Départs des courses dans les vidéos', 'chronos.py', *args) != 0
            # --hors-ligne: la page est reconstruite à partir du cache de l'étape 1, sans nouveau téléchargement
            if etape('Page du site avec les départs', 'collecte.py', '--hors-ligne', *options) != 0:
                sys.exit('\nÉchec de la reconstruction de la page.')

    code = 1 if echec_video else 0
    if a.publier:
        if etape('Vérification de la page', 'verifier.py') != 0:
            sys.exit('\nPage incomplète: rien n\'est publié. Relancer plus tard.')
        code = max(code, publier())
    if echec_video:
        print('\nTerminé avec des erreurs dans les vidéos (voir ci-dessus). Relancer une vidéo avec --video ID.')
    else:
        print('\nSite à jour: docs/index.html')
    return code


if __name__ == '__main__':
    sys.exit(main())
