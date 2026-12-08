#!/usr/bin/env python3
"""Repère le début de chaque course dans une diffusion YouTube en lisant l'infographique à l'écran (OCR).

Usage:  python3 chronos.py --nouveaux [--cookies chrome]                      (toutes les vidéos courte et longue piste pas encore traitées)
        python3 chronos.py VIDEO_ID [--cookies chrome] [--evenement CODE]   (une vidéo: lit quelques images du flux, écrit data/chronos.json)
        python3 chronos.py VIDEO_ID --complet [--pas 10]                      (télécharge toute la vidéo: plus lent et plus lourd)
        python3 chronos.py --image image.png --video VIDEO_ID       (test: une seule image, sans télécharger)
Prérequis: yt-dlp, ffmpeg, tesseract (aucune bibliothèque Python à installer).

Principe: toutes les `pas` secondes, on lit deux zones de l'image. Un code de course (« 12C ») ou les noms des patineurs
affichés identifient la course, en les comparant à la liste des participants de la compétition (lue dans docs/index.html).
Longue piste (Coupe Jeunesse): les départs groupés (300, 1000, 1500 m, mass start) affichent le même bandeau « 5D: 35.4 » que la
courte piste; le 500 m se patine en paires et n'affiche que deux noms (pas de code): une paire est reconnue à ses deux noms.
Résultat: chronos.json = {video_id: {code_de_course: seconde_du_depart}}.
"""
import argparse, bisect, collections, concurrent.futures as cf, glob, json, os, re, subprocess, sys, tempfile, threading, unicodedata

import os
RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # racine du dépôt (scripts/ est un cran plus bas)
DATA = os.path.join(RACINE, 'data')        # données: JSON, rapports et cache/
WEB = os.path.join(RACINE, 'docs')         # page publiée par GitHub Pages (dossier /docs)
CHRONOS = os.path.join(DATA, 'chronos.json')

# Zones lues (x, y, largeur, hauteur en fraction de l'image). Chaque diffuseur a sa mise en page: en ajouter au besoin.
# nom: ((x, y, largeur, hauteur), mode tesseract: 6 = bloc de texte, 7 = une seule ligne)
ZONES = {'bas-gauche': ((0.03, 0.60, 0.30, 0.37), 6),   # Alma: liste des patineurs
         'etiquette': ((0.04, 0.62, 0.12, 0.055), 7),   # Alma: étiquette « 12C: terminé » / « 16A: 01:42.8 »
         'panneau': ((0.08, 0.05, 0.88, 0.62), 6)}      # Sherbrooke: panneau plein écran « 8B 500 Qualification… » + liste
SEUIL = 150    # pixels plus clairs que ça = texte blanc de l'infographique
HAUTEUR = 480  # hauteur max. du flux lu; la longue piste (bandeau plus petit à l'écran) passe à 720, voir plus bas
AVANCE = 5     # le lien démarre quelques secondes avant la première image où la course est reconnue

def norm(s): return re.sub(r'[^a-z ]', ' ', unicodedata.normalize('NFD', s.lower()).encode('ascii', 'ignore').decode())

def charger_roster(video_id, evenement=None):
    """{code de course: ensemble de noms de famille normalisés} de la compétition qui a cette vidéo."""
    h = open(os.path.join(WEB, 'index.html'), encoding='utf-8').read()
    d = json.JSONDecoder().raw_decode(h[h.index('const DATA=') + 11:].removeprefix('/*DATA*/'))[0]
    if not evenement:
        evenement = next((c for c, vs in d['videos'].items() if any(video_id in v['u'] for v in vs)), None)
    if not evenement: sys.exit(f'Compétition introuvable pour {video_id}: ajoutez --evenement CODE')
    roster = collections.defaultdict(set)
    for p in d['skaters']:
        if evenement in p['e']:
            nom = norm(p['n'].split(',')[0]).split()
            for r in p['e'][evenement]['r']: roster[r[0]] |= {w for w in nom if len(w) > 2}
    return roster

def type_video(video_id, evenement=None):
    """'CP' ou 'LP' selon la compétition qui a cette vidéo."""
    h = open(os.path.join(WEB, 'index.html'), encoding='utf-8').read()
    d = json.JSONDecoder().raw_decode(h[h.index('const DATA=') + 11:].removeprefix('/*DATA*/'))[0]
    if not evenement: evenement = next((c for c, vs in d['videos'].items() if any(video_id in v['u'] for v in vs)), None)
    return next((e['type'] for e in d['events'] if e['code'] == evenement), 'CP')

def multi_jours(video_id, evenement=None):
    """True si la compétition de cette vidéo dure plusieurs jours (provinciales): chaque vidéo ne couvre alors qu'une partie des courses."""
    h = open(os.path.join(WEB, 'index.html'), encoding='utf-8').read()
    d = json.JSONDecoder().raw_decode(h[h.index('const DATA=') + 11:].removeprefix('/*DATA*/'))[0]
    if not evenement: evenement = next((c for c, vs in d['videos'].items() if any(video_id in v['u'] for v in vs)), None)
    return any(e['code'] == evenement and e.get('fin') for e in d['events'])

def videos_a_traiter(deja):
    """Vidéos de compétitions (courte et longue piste, listées dans index.html) qui n'ont pas encore de résultat dans chronos.json."""
    h = open(os.path.join(WEB, 'index.html'), encoding='utf-8').read()
    d = json.JSONDecoder().raw_decode(h[h.index('const DATA=') + 11:].removeprefix('/*DATA*/'))[0]
    ids = []
    for code, vs in d['videos'].items():
        for v in vs:
            m = re.search(r'[?&]v=([\w-]{11})', v['u'])
            if m and m[1] not in deja and m[1] not in ids: ids.append(m[1])
    return ids

def filtre(zone):
    x, y, w, h = zone
    return (f"crop=iw*{w}:ih*{h}:iw*{x}:ih*{y},scale=iw*3:-1,format=yuv420p,"
            f"lutyuv=y='if(gt(val,{SEUIL}),255,0)',format=gray")

def lire(png, psm=6):
    return subprocess.run(['tesseract', png, '-', '--psm', str(psm)], capture_output=True, text=True).stdout

def identifier(textes, roster):
    """Texte(s) lu(s) dans une image -> (code, score) ou None. Le code lu doit exister dans la compétition; les noms
    départagent (et peuvent à eux seuls identifier la course quand le code est illisible)."""
    texte = ' '.join(textes)
    mots = set(norm(texte).split())
    def nb(c): return sum(w in mots for w in roster[c])                  # noms reconnus
    def score(c): return (nb(c), nb(c) / max(len(roster[c]), 1))         # d'abord le nombre: 22A (4 noms) ⊂ 16A (8 noms)
    etiquette = {c.upper() for c in re.findall(r'\b(\d{1,2}[A-Za-z])\s*:', texte)} & set(roster)   # « 12C: terminé »
    autres = {c.upper() for c in re.findall(r'\b(\d{1,2}[A-Za-z])\b', texte)} & set(roster)
    codes = etiquette | {c for c in autres if score(c)[1] >= 0.3}   # « 2A » dans « Interrégionale 2A » ne compte pas seul
    if codes:
        c = max(codes, key=score); return c, score(c)[1]
    c = max(roster, key=score, default=None)
    if not c: return None
    # une paire (500 m longue piste) n'a que deux noms et pas de code à l'écran: les deux noms doivent être lus.
    # Un groupe plus nombreux qui contient les mêmes noms (300 m) l'emporte dans max() quand il est à l'écran.
    paire = len(roster[c]) == 2 and nb(c) == 2
    return (c, score(c)[1]) if (nb(c) >= 3 and score(c)[1] >= 0.6) or paire else None

def etat(textes, code):
    """État lu dans l'étiquette de la course: ('course', secondes écoulées) pendant (« 16A: 01:42.8 »), ('fini', None) après
    (« 12C: terminé »), ('avant', None) avant le départ (« 7A » seul), (None, None) si illisible. textes[1] = zone de l'étiquette."""
    c = re.escape(code)
    for t in textes:
        m = re.search(r'\b' + c + r'\s*:\s*(?:(\d{1,2})\s*:\s*)?(\d{1,3})\s*[.,]\s*(\d)\b', t)
        if m:
            e = int(m[1] or 0) * 60 + int(m[2]) + int(m[3]) / 10
            if e <= 900: return 'course', e
        if re.search(r'\b' + c + r'\s*:\s*[tT]erm', t): return 'fini', None
    if len(textes) > 1 and re.search(r'\b' + c + r'\b', textes[1]) and ':' not in textes[1]: return 'avant', None
    return None, None

def lire_textes(png):
    textes = []
    with tempfile.TemporaryDirectory() as d:   # dossier propre à chaque appel: plusieurs images lues en parallèle
        for nom, (z, psm) in ZONES.items():
            sortie = os.path.join(d, nom + '.png')
            subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', png, '-vf', filtre(z), '-frames:v', '1', sortie], check=True)
            textes.append(lire(sortie, psm))
    return textes

def args_cookies(nav):
    """--cookies chrome (navigateur local) ou --cookies cookies.txt (fichier Netscape)."""
    if not nav: return []
    return ['--cookies', nav] if os.path.isfile(nav) else ['--cookies-from-browser', nav]

def analyser_image(png, roster):
    return identifier(lire_textes(png), roster)

def echantillonner(video_id, pas, dossier, navigateur=None):
    mp4 = os.path.join(dossier, video_id + '.mp4')
    if not os.path.exists(mp4):
        cookies = args_cookies(navigateur)   # si YouTube demande de confirmer qu'on n'est pas un robot
        subprocess.run(['yt-dlp', '-f', f'bv*[height<={HAUTEUR}]/b[height<={HAUTEUR}]', '--no-playlist', *cookies,
                        '-o', mp4, f'https://www.youtube.com/watch?v={video_id}'], check=True)
    cmd = ['ffmpeg', '-y', '-loglevel', 'error', '-i', mp4, '-filter_complex',
           f'[0:v]fps=1/{pas},split={len(ZONES)}' + ''.join(f'[s{i}]' for i in range(len(ZONES))) + ';' +
           ';'.join(f'[s{i}]{filtre(z)}[z{i}]' for i, (z, _) in enumerate(ZONES.values()))]
    for i, nom in enumerate(ZONES): cmd += ['-map', f'[z{i}]', os.path.join(dossier, f'{nom}_%05d.png')]
    subprocess.run(cmd, check=True)

def traiter_video(video_id, roster, pas, dossier, navigateur=None):
    echantillonner(video_id, pas, dossier, navigateur)
    n = len(glob.glob(os.path.join(dossier, f'{next(iter(ZONES))}_*.png')))
    def une(i):
        return i, lire_zones(dossier, i)
    def lire_zones(dossier, i): return [lire(os.path.join(dossier, f'{nom}_{i:05d}.png'), psm) for nom, (_, psm) in ZONES.items()]
    vus = collections.defaultdict(list)
    with cf.ThreadPoolExecutor(os.cpu_count() or 4) as ex:
        for i, textes in ex.map(une, range(1, n + 1)):
            r = identifier(textes, roster)
            if r: vus[r[0]].append((i - 1) * pas)
    depart, incertains = {}, []
    for code, ts in vus.items():
        confirme = next((t for t in ts if any(0 < u - t <= 60 for u in ts)), None)  # vu au moins 2 fois en 60 s
        if confirme is not None: depart[code] = max(0, confirme - AVANCE)
        else: incertains.append(code)
    manquants = sorted(set(roster) - set(depart))
    print(f'{video_id}: {len(depart)}/{len(roster)} courses repérées sur {n} images; incertaines: {incertains}; manquantes: {manquants}')
    return dict(sorted(depart.items(), key=lambda x: x[1]))


# ---------------------------------------------------------------------------------------------------------------
# Mode par défaut: quelques images du flux (lecture partielle), sans télécharger la vidéo
# ---------------------------------------------------------------------------------------------------------------
AVANCE_IMAGES = 10   # le départ est connu à quelques secondes près (dichotomie): on recule un peu plus

def cle_ordre(c):
    m = re.match(r'(\d+)([A-Z]*)', c); return (int(m[1]), m[2])

class Sondeur:
    """Lit une image de la vidéo à un instant donné en n'allant chercher que le morceau de flux nécessaire (480p)."""
    def __init__(self, video_id, roster, dossier, navigateur=None):
        self.id, self.roster, self.nav = video_id, roster, navigateur
        self.page = f'https://www.youtube.com/watch?v={video_id}'
        self.verrou, self.url = threading.Lock(), None
        self.fichier = os.path.join(dossier, 'sondages.json')   # reprise possible si on relance
        brut = json.load(open(self.fichier)) if os.path.exists(self.fichier) else {}
        if 'codes' in brut:   # {codes: {instant: code}, etats: {instant: [code, état, secondes écoulées]}}
            self.vus = {int(k): v for k, v in brut['codes'].items()}
            self.etats = {int(k): tuple(v) for k, v in brut.get('etats', {}).items()}
        else:                 # ancien format {instant: code}: sans état
            self.vus = {int(k): v for k, v in brut.items()}
            self.etats = {t: (c, None, None) for t, c in self.vus.items()}
    def cookies(self): return args_cookies(self.nav)
    def adresse(self, renouveler=False):
        with self.verrou:
            if self.url is None or renouveler:
                r = subprocess.run(['yt-dlp', '-g', '-f', f'bv*[height<={HAUTEUR}]', '--no-playlist', *self.cookies(), self.page], capture_output=True, text=True)
                if r.returncode or not r.stdout.strip(): sys.exit('yt-dlp a échoué (essayez --cookies chrome):\n' + r.stderr[-400:])
                self.url = r.stdout.strip().splitlines()[0]
            return self.url
    def duree(self):
        r = subprocess.run(['yt-dlp', '--no-playlist', '--print', 'duration', *self.cookies(), self.page], capture_output=True, text=True)
        return int(float(r.stdout.strip().splitlines()[-1]))
    def sonder(self, t):
        if t in self.etats: return self.vus[t]
        with tempfile.TemporaryDirectory() as d:
            png = os.path.join(d, 'image.png')
            for essai in range(2):   # 2e essai avec une adresse renouvelée (elle expire après quelques heures)
                r = subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-probesize', '2M', '-analyzeduration', '2M', '-ss', str(t),
                                    '-i', self.adresse(renouveler=essai > 0), '-frames:v', '1', png], capture_output=True, text=True)
                if r.returncode == 0 and os.path.exists(png): break
            else:
                print(f'  ! image à {t} s illisible: {r.stderr[-150:]}', file=sys.stderr); return None
            textes = lire_textes(png)
        res = identifier(textes, self.roster)
        self.vus[t] = res[0] if res else ''
        self.etats[t] = (self.vus[t],) + (etat(textes, self.vus[t]) if self.vus[t] else (None, None))
        return self.vus[t]
    def lot(self, instants, travailleurs):
        instants = sorted({t for t in instants if t not in self.etats})
        with cf.ThreadPoolExecutor(travailleurs) as ex: list(ex.map(self.sonder, instants))
        json.dump({'codes': {str(k): v for k, v in sorted(self.vus.items())}, 'etats': {str(k): list(v) for k, v in sorted(self.etats.items())}}, open(self.fichier, 'w'))
        print(f'  {len(instants)} images lues ({len(self.vus)} au total)')

def sequences(vus):
    """{code: [liste de séquences d'instants consécutifs où le code est lu]}. Une lecture ratée isolée ne coupe pas la séquence."""
    seq, cur, manque = collections.defaultdict(list), None, 0
    for t, c in sorted(vus.items()):
        if c and cur and cur[0] == c: cur[1].append(t); manque = 0
        elif not c and cur and manque == 0: manque = 1
        elif c: cur, manque = (c, [t]), 0; seq[c].append(cur[1])
        else: cur = None
    return seq

def meilleure(ss): return min(ss, key=lambda r: (-len(r), r[0]))

def premiers(vus):
    """{code: début de sa plus longue séquence}. Une course peut apparaître brièvement avant une pause, puis être courue
    après: la séquence la plus longue (à égalité, la première) est la vraie course; les détections isolées sont du bruit."""
    p = {}
    for c, ss in sequences(vus).items():
        p[c] = meilleure(ss)[0]
    return p

def coherents(p):
    """Garde la plus longue suite de courses dont l'ordre des codes suit l'ordre du temps (écarte les fausses détections)."""
    items = sorted(p.items(), key=lambda x: cle_ordre(x[0]))
    fins, idx, prec = [], [], [None] * len(items)
    for i, (_, t) in enumerate(items):
        k = bisect.bisect_right(fins, t)
        if k == len(fins): fins.append(t); idx.append(i)
        else: fins[k] = t; idx[k] = i
        prec[i] = idx[k - 1] if k else None
    suite, i = [], idx[-1] if idx else None
    while i is not None: suite.append(items[i]); i = prec[i]
    return dict(suite[::-1])

def affiner(s, travailleurs, rondes=3):
    """Dichotomie: entre le dernier sondage où la course n'était pas encore là et le premier où elle l'était."""
    for _ in range(rondes):
        req = []
        for c, t in coherents(premiers(s.vus)).items():
            avant = max((u for u in s.vus if u < t), default=None)
            if avant is not None and t - avant > 4: req.append((avant + t) // 2)
        if not req: break
        s.lot(req, travailleurs)

AVANCE_COURSE = 5   # quand le chronomètre est lu, le départ est connu à la seconde près

def preciser(s, fenetres, travailleurs, rondes=8):
    """Départ réel de chaque course, par dichotomie: on cherche une image où le chronomètre tourne (« 16A: 01:42.8 »);
    départ = instant de l'image - temps écoulé. fenetres = {code: (début, fin) de l'affichage de la course}."""
    f, reel = {c: [t0 - 1, t1 + 1] for c, (t0, t1) in fenetres.items()}, {}
    for _ in range(rondes):
        req = {}
        for c, (a, b) in f.items():
            if c in reel: continue
            for t, (cc, et, e) in sorted(s.etats.items()):
                if cc != c or not a < t < b: continue
                if et == 'course' and e is not None and fenetres[c][0] - 30 <= t - e <= fenetres[c][1]: reel[c] = round(t - e); break
                if et == 'avant': a = max(a, t)
                elif et == 'fini': b = min(b, t); break
            f[c] = [a, b]
            if c in reel or b - a <= 3: continue
            m = (a + b) // 2
            for _ in range(6):                  # évite un instant déjà lu sans état (ancien cache)
                if m not in s.etats: break
                m += 1
            if a < m < b and m not in s.etats: req[c] = m
        if not req: break
        s.lot(set(req.values()), travailleurs)
    return reel

def traiter_images(video_id, roster, grille, dossier, navigateur=None, travailleurs=6, sondeur=None, multi=False):
    """multi: compétition de deux jours, une vidéo par jour. Les courses de l'autre jour ne sont pas dans cette vidéo: le balayage
    fin ne cherche donc que les courses manquantes situées entre deux courses repérées."""
    s = sondeur or Sondeur(video_id, roster, dossier, navigateur)
    duree = s.duree()
    print(f'{video_id}: {duree // 3600} h {duree % 3600 // 60:02d}, une image toutes les {grille} s, {travailleurs} lectures en parallèle')
    s.lot(range(0, duree, grille), travailleurs)
    affiner(s, travailleurs)
    # courses jamais vues (trop courtes pour la grille): balayage plus fin entre leurs voisines dans l'ordre des codes
    p, ordre, req = coherents(premiers(s.vus)), sorted(roster, key=cle_ordre), []
    for i, c in enumerate(ordre):
        if c in p: continue
        av = next((p[x] for x in reversed(ordre[:i]) if x in p), None)
        ap = next((p[x] for x in ordre[i + 1:] if x in p), None)
        if multi and (av is None or ap is None): continue   # avant la première ou après la dernière course vue: autre jour
        av = 0 if av is None else av; ap = duree if ap is None else ap
        req += range(av + 15, ap, 15)
    if req:
        print(f'  balayage fin pour {len(set(ordre) - set(p))} courses manquantes')
        s.lot(sorted(set(req))[:500], travailleurs); affiner(s, travailleurs)
    p = coherents(premiers(s.vus))
    seq = {c: meilleure(ss) for c, ss in sequences(s.vus).items()}
    print('  recherche du départ réel (chronomètre à l\'écran)')
    reel = preciser(s, {c: (seq[c][0], seq[c][-1]) for c in p}, travailleurs)
    depart, prec = {}, None
    for c, t in sorted(p.items(), key=lambda x: x[1]):
        d = max(0, reel[c] - AVANCE_COURSE) if c in reel else max(0, t - AVANCE_IMAGES)
        if prec is not None and d < prec:   # incohérent avec la course précédente: retour au début de l'affichage
            d, reel = max(0, t - AVANCE_IMAGES), {k: v for k, v in reel.items() if k != c}
        depart[c], prec = d, d
    print(f'  départ lu au chronomètre pour {len(reel)} courses; début de l\'affichage pour les {len(depart) - len(reel)} autres')
    ecartes = sorted(set(premiers(s.vus)) - set(p))
    attendues = set(roster)
    if multi and depart:   # seules les courses entre la première et la dernière repérées sont attendues dans cette vidéo
        lo, hi = min(depart, key=cle_ordre), max(depart, key=cle_ordre)
        attendues = {c for c in roster if cle_ordre(lo) <= cle_ordre(c) <= cle_ordre(hi)}
    print(f'{video_id}: {len(depart)}/{len(attendues)} courses repérées avec {len(s.vus)} images; incohérentes écartées: {ecartes}; '
          f'manquantes: {sorted(attendues - set(depart), key=cle_ordre)}')
    return depart

if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('video', nargs='?'); a.add_argument('--video', dest='video2'); a.add_argument('--image')
    a.add_argument('--pas', type=int, default=10); a.add_argument('--evenement'); a.add_argument('--cookies', help='ex. chrome, safari, firefox'); a.add_argument('--complet', action='store_true', help='télécharger toute la vidéo')
    a.add_argument('--nouveaux', action='store_true', help='traiter toutes les vidéos pas encore dans chronos.json')
    a.add_argument('--grille', type=int, default=None, help='secondes entre deux images (mode par défaut; 60 en courte piste, 30 en longue piste)'); a.add_argument('--travailleurs', type=int, default=6)
    a = a.parse_args(); vid = a.video or a.video2
    if a.image: print(analyser_image(a.image, charger_roster(vid, a.evenement))); sys.exit()
    out = json.load(open(CHRONOS, encoding='utf-8')) if os.path.exists(CHRONOS) else {}
    ids = videos_a_traiter(set(out)) if a.nouveaux else [vid]
    if not ids: print('Rien de nouveau: toutes les vidéos courte piste ont déjà un résultat dans chronos.json.')
    echecs = []
    for vid in ids:
        HAUTEUR = 720 if type_video(vid, a.evenement) == 'LP' else 480   # à 480 p le texte du bandeau longue piste (7 px) est souvent illisible
        try:
            roster = charger_roster(vid, a.evenement)
            dossier = os.path.join(DATA, 'cache', 'chronos', vid); os.makedirs(dossier, exist_ok=True)
            out[vid] = traiter_video(vid, roster, a.pas, dossier, a.cookies) if a.complet else traiter_images(vid, roster, a.grille or (30 if type_video(vid, a.evenement) == 'LP' else 60), dossier, a.cookies, a.travailleurs, multi=multi_jours(vid, a.evenement))
        except (SystemExit, Exception) as e:   # une vidéo en échec ne bloque pas les suivantes
            if isinstance(e, SystemExit) and not e.code: raise
            print(f'{vid}: échec ({e})', file=sys.stderr); echecs.append(vid); continue
        json.dump(out, open(CHRONOS, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)   # enregistré après chaque vidéo
    if echecs: sys.exit(f'Vidéos en échec: {echecs}')
