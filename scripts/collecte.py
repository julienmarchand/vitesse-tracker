#!/usr/bin/env python3
"""Collecte les résultats de resultatsendirect.org, associe les vidéos YouTube et génère docs/index.html.

Usage:  python3 collecte.py                 (télécharge tout, écrit docs/index.html)
        python3 collecte.py --hors-ligne    (n'utilise que le dossier data/cache/)
Aucune dépendance: bibliothèque standard de Python 3.9+.
"""
import time, argparse, collections, csv, html.parser, io, json, os, re, shutil, subprocess, sys, unicodedata, urllib.error, urllib.parse, urllib.request, xml.etree.ElementTree as ET
from datetime import date, timedelta
from decimal import Decimal
from verifier import generer_page, lien_permis

import os
RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # racine du dépôt (scripts/ est un cran plus bas)
DATA = os.path.join(RACINE, 'data')        # données: JSON, rapports et cache/
WEB = os.path.join(RACINE, 'docs')         # page publiée par GitHub Pages (dossier /docs)

BASE = 'https://resultatsendirect.org/gcpvsync/'
# Flux YouTube (RSS): chaîne PatinVitesseQc (courte piste), sa liste de lecture, et @PatinVitesseQcCDG (Centre de glaces Intact Assurance: longue piste).
# Listes de compétitions (une par saison). Les fichiers .txt de chaque compétition sont lus au même endroit.
LISTES = ['compes.json']   # saison courante; les saisons passées viennent des PDF de PVQ (SAISONS_PDF)
# Page « Résultats » de chaque saison passée sur le site de Patinage de vitesse Québec
SAISONS_PDF = {'2025-2026': 'https://www.patinagedevitessequebec.ca/fr/fichiers/10789.html',
               '2024-2025': 'https://www.patinagedevitessequebec.ca/fr/fichiers/10161.html'}
# Galeries photos de PVQ (Pixieset): une page par saison, « saison-2026-2027/ »
GALERIES = 'https://photospatinagedevitessequebec.mypixieset.com/'
GALERIES_VUES = os.path.join(DATA, 'galeries.json')  # mémoire des galeries déjà vues: sert quand le site ne répond pas
# Sections de chaque galerie: {adresse de la galerie: {nom de la section: fin de son adresse}}. Relevé à la main: Pixieset bloque la
# lecture automatique des galeries (vérification anti-robots). La collecte signale les galeries qui n'y sont pas encore.
SECTIONS_PHOTOS = os.path.join(DATA, 'sections_photos.json')
PATINEURS_MANUELS = os.path.join(DATA, 'patineurs_manuels.json')  # noms absents d'un PDF: {code: {nom, cat: '10 ans F', club}}
VIDEOS_VUS = os.path.join(DATA, 'videos_vus.json')  # mémoire des vidéos déjà vues: un flux RSS ne contient que les ~15 plus récentes
FLUX = ['https://www.youtube.com/feeds/videos.xml?channel_id=UC4H5zRPOMLrn1X3CQ6lkYmg',
        'https://www.youtube.com/feeds/videos.xml?playlist_id=PLq7_k0MCehj8WAy26TLDw9b2FWcyDX1m6',
        'https://www.youtube.com/feeds/videos.xml?channel_id=UCfxsdqbjfbGb5cxZB00Kl0g']
SAISON = 2026  # année de début de la saison (sert aux dates sans année)
# Codes de clubs du système longue piste -> noms complets des fichiers GCPV. Codes inconnus: affichés tels quels.
CODES = {'AMQ': 'Amqui', 'BRM': 'Brampton', 'CGY': 'Calgary', 'CTG': 'Châteauguay', 'DRU': 'Drummondville', 'GAT': 'Gatineau',
         'GLO': 'Gloucester Concordes', 'HAM': 'Hamilton', 'KIT': 'Kitchener-Waterloo Sertoma', 'LAV': 'CRCP-Laval',
         'CRCP-LAVAL': 'CRCP-Laval', 'CRCP \x13 LAV': 'CRCP-Laval', 'LEV': 'Lévis', 'LMI': 'La Mitis', 'LON': 'Longueuil',
         'MAH': 'Montréal-Ahuntsic', 'MCS': 'Montréal Centre-Sud', 'MGA': 'Montréal-Gadbois', 'MIL': 'Milton',
         'OTP': 'Ottawa Pacers', 'OTT': 'Ottawa Pacers', 'RDL': 'Rivière-du-Loup', 'RIM': 'Rimouski', 'RLA': 'Région Lanaudière',
         'SHE': 'Sherbrooke', 'SJU': 'Sainte-Julie', 'SPE': 'Speedy kids oval program society', 'TRI': 'Trois-Rivières',
         'VQC': 'Ville de Québec',
         # Liste officielle des clubs de PVQ (patinagedevitessequebec.ca/fr/page/clubs/clubs.html)
         'MNO': 'Montréal-Nord', 'POR': 'Portneuf', 'DRM': 'Drummondville', 'VIC': 'Victoriaville', 'BCO': 'Baie-Comeau',
         'GAS': 'Gaspé', 'MAT': 'Matane', 'LAS': 'LaSalle', 'WIS': 'West Island', 'SGB': 'St-Gabriel-de-Brandon',
         'MSJ': 'Mirabel-St-Jérôme', 'PDH': "Pays d'en Haut", 'ROS': 'Rosemère', 'LCE': 'Laval Centre', 'LSF': 'Laval St-François',
         'ODL': 'Ouest de Laval', 'MPM': 'Maîtres patineurs de Montréal', 'MHM': 'Mercier-Hochelaga-Maisonneuve',
         'MSM': 'Montréal-St-Michel', 'PAT': 'Pointe-aux-Trembles', 'FAR': 'Farnham', 'SHY': 'St-Hyacinthe', 'ALM': 'Alma',
         'CHI': 'Chicoutimi', 'DOL': 'Dolbeau', 'JON': 'Jonquière', 'LBA': 'La Baie', 'ROB': 'Roberval', 'SFE': 'St-Félicien',
         'TLA': 'Trois-Lacs', 'VRL': 'VRL Le Club', 'RVG': 'Roller Vitesse Gatineau', 'GEGB': 'CEGB'}
# Variantes d'un même club (comparées sans accents ni ponctuation) -> nom retenu
ALIAS_CLUBS = {'CPVVQ': 'Ville de Québec', 'VQC': 'Ville de Québec', 'Ste-Julie': 'Sainte-Julie', 'Chateauguay': 'Châteauguay',
               'Région Lanaudière': 'Lanaudière', 'Montréal Ahuntsic': 'Montréal-Ahuntsic', 'Montréal Centre-Sud': 'Montréal-Centre-Sud',
               'Mitis': 'La Mitis', 'Laval St-Francois': 'Laval St-François', 'Laval-Ouest': 'Ouest de Laval', 'Laval Ouest': 'Ouest de Laval',
               'Mirabel St-Jérôme': 'Mirabel-St-Jérôme', 'Saint-Gabriel de Brandon': 'St-Gabriel-de-Brandon', 'Pointe aux Trembles': 'Pointe-aux-Trembles', 'Saint-Hyacinthe': 'St-Hyacinthe', 'Saint-Félicien': 'St-Félicien', 'Montréal Nord': 'Montréal-Nord',
               'Montréal Mercier-Hochelaga-Maisonneuve': 'Mercier-Hochelaga-Maisonneuve', 'Saint-Gabriel-de-Brandon': 'St-Gabriel-de-Brandon', 'New Brunswick': 'Nouveau-Brunswick', "Pays d'en haut": "Pays d'en Haut", 'MSJ': 'Mirabel-St-Jérôme'}
MOIS = {'janvier': 1, 'février': 2, 'mars': 3, 'avril': 4, 'mai': 5, 'juin': 6, 'juillet': 7, 'août': 8,
        'sept': 9, 'septembre': 9, 'oct': 10, 'octobre': 10, 'nov': 11, 'novembre': 11, 'décembre': 12}

# Périmètre actuel: circuits Interrégional et Provincial (courte piste), Coupe Jeunesse (longue piste) et Championnats québécois
# 10-12 ans (mêmes patineurs que l'Interrégional). `--tout` l'enlève.
def dans_perimetre(*textes):
    t = norm(' '.join(textes))
    return 'interregion' in t or 'provincial' in t or 'coupe jeunesse' in t or bool(re.search(r'\b10\s*-\s*12\s*ans\b', t))

def circuit_de(nom, sec):
    """Circuit d'une compétition, pour le sélecteur de la page. Les libellés des sources varient (« Circuit Interrégional »,
    « Interrégional courte piste », « Coupe jeunesse longue piste »...): on les ramène à un nom unique."""
    n, s = norm(nom), norm(sec)
    if 'coupe jeunesse' in n or 'coupe jeunesse' in s: return 'Coupe Jeunesse'
    if re.search(r'\b10\s*-\s*12\s*ans\b', n): return 'Championnats québécois 10-12 ans'
    if 'provincial' in n or 'provincial' in s: return 'Provincial'
    if 'interregion' in n or 'interregion' in s: return 'Interrégional'
    return re.sub(r'^Circuit\s+', '', sec.strip()) or nom.strip()

def norm(s):
    s = unicodedata.normalize('NFD', s).encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', s.lower()).strip()

def cle_club(c): return re.sub(r'[^a-z0-9]', '', norm(c))
_ALIAS = {cle_club(k): v for k, v in ALIAS_CLUBS.items()}
def canon(club):
    club = re.split(r'\s{2,}', club.strip())[0].strip()   # « Lévis        55. » -> « Lévis » (reste de la colonne suivante)
    if club in CODES: club = CODES[club]                    # codes officiels (FAR, SHY, TLA...)
    return _ALIAS.get(cle_club(club), club)

# Clubs officiels de PVQ (patinagedevitessequebec.ca/fr/page/clubs/clubs.html): le sélecteur les présente en premier
OFFICIELS = ['MNO', 'POR', 'VQC', 'DRU', 'VIC', 'LEV', 'BCO', 'AMQ', 'GAS', 'LMI', 'MAT', 'RIM', 'RDL', 'SHE', 'LAS', 'WIS', 'RLA',
             'SGB', 'MSJ', 'PDH', 'ROS', 'LAV', 'LCE', 'LSF', 'ODL', 'TRI', 'MPM', 'MAH', 'MCS', 'MGA', 'MHM', 'MSM', 'PAT', 'GAT',
             'FAR', 'SHY', 'LON', 'SJU', 'ALM', 'CHI', 'DOL', 'JON', 'LBA', 'ROB', 'SFE', 'CTG', 'TLA', 'VRL', 'RVG', 'GEGB']
CENTRES = ['Centre national courte piste', 'CRCE']   # centres d'entraînement sans code

ATTENTES = (2, 4, 8, 16)   # secondes entre les essais d'un téléchargement: le délai double à chaque échec
_EN_PANNE = set()           # serveurs qui n'ont répondu à aucun essai: on ne les attend plus, le cache prend le relais

def telecharger(url, entetes, delai):
    """Contenu de l'URL (octets). Réessaie avec un délai qui double quand le serveur ne répond pas ou renvoie une erreur
    passagère (5xx, 429); une autre erreur HTTP (404, 403...) est définitive."""
    if not url.startswith('https://'): raise ValueError(f'adresse refusée (https seulement): {url}')
    hote = urllib.parse.urlsplit(url).netloc
    if hote in _EN_PANNE: raise OSError(f'{hote} ne répond pas, essai sauté')
    for attente in (*ATTENTES, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=entetes), timeout=delai) as r: return r.read()
        except Exception as e:
            http = isinstance(e, urllib.error.HTTPError)
            if http and e.code < 500 and e.code != 429: raise
            if attente is None:
                if not http: _EN_PANNE.add(hote)
                raise
            print(f'  … {url}: {e}; nouvel essai dans {attente} s', file=sys.stderr); time.sleep(attente)

def fetch(url, cache, hors_ligne, valide=None):
    """Texte de l'URL (copié dans cache/), ou None si indisponible. Une réponse refusée par `valide` (ex. la page d'accueil
    que le serveur renvoie pour une adresse inconnue) n'écrase pas le cache."""
    chemin = os.path.join(cache, re.sub(r'[^\w.-]', '_', url.split('//')[-1]))
    if not hors_ligne:
        try:
            texte = telecharger(url, {'User-Agent': 'patinage-site'}, 30).decode('utf-8')
            if valide is None or valide(texte):
                open(chemin, 'w', encoding='utf-8').write(texte)
                return texte
        except Exception as e:
            print(f'  ! {url}: {e}', file=sys.stderr)
    if os.path.exists(chemin):
        texte = open(chemin, encoding='utf-8').read()
        if valide is None or valide(texte): return texte
    return None

def temps(t):
    """'2.3013' -> '2:30.13'; '0.45141' -> '45.141' (format GCPV: minutes.SSfff). Arrondi à 5 décimales: certains fichiers
    contiennent du bruit de calcul ('0.43440000000000006')."""
    m, f = str(Decimal(t).quantize(Decimal('0.00001'))).split('.')
    f = f.rstrip('0').ljust(4, '0'); ss, r = f[:2], f[2:]
    return f'{int(m)}:{ss}.{r}' if int(m) else f'{int(ss)}.{r}'

def ms(t):
    m, s, x = t // 60000, (t // 1000) % 60, t % 1000
    return f'{m}:{s:02d}.{x:03d}' if m else f'{s}.{x:03d}'

# Les lecteurs produisent des lignes brutes; construire() les regroupe ensuite par patineur.
#   ('r', événement, nom, club, âge, catégorie, [course, distance, manche, rang, temps, points, statut])
#   ('c', événement, nom, club, [catégorie, position, points])      <- classement final
def sans_etiquette(prenom):
    """'Magalie(VQC)' -> 'Magalie': le fichier colle parfois le club d'origine (code entre parenthèses) au prénom, ce qui
    séparerait le patineur de ses autres compétitions."""
    return re.sub(r'\s*\([A-Za-z]{2,4}\)\s*$', '', prenom.strip())

def lire_evenement(code, texte, lignes):
    cur, classement, cats, n0 = None, False, {}, len(lignes)
    for row in csv.reader(io.StringIO(texte)):
        if not row: continue
        if row[0].startswith(';'):
            classement = classement or row[0] == ';CLASSEMENT'; continue
        try:
            if row[0]:  # en-tête de course
                titre = row[3].strip(); cur = None
                m = re.match(r'(Mass start)\s*(\d+)m\s+(\w+)', titre, re.I)
                if m: dist, etape, n = f'Mass start {m[2]} m', m[3], int(m[2])
                else:
                    m = re.match(r'(S\s+)?(\d+)\s+(\w+(?:-\w+)?)', titre)   # « 500 Qualification... », « 500 Demi-Finale... »
                    if not m: continue
                    dist, etape, n = f"{'S ' if m[1] else ''}{m[2]} m", m[3], int(m[2])
                cur = {'c': row[0], 'd': dist, 's': 'Qualif.' if etape.startswith('Qual') else 'Demi-finale' if etape.lower().startswith('demi') else etape, 'n': n}
            elif not classement and cur and len(row) >= 11:
                _, _, _, nom, prenom, club, rang, tm, pts, st, age = row[:11]
                info = st.startswith('AV-')  # « avance en finale A/B... »: information, pas une pénalité; le temps reste valide
                masque = (st != '.' and not info) or float(tm) == 0 or (cur['s'] == 'Qualif.' and cur['n'] == 1500)
                lignes.append(('r', code, f'{nom.strip()}, {sans_etiquette(prenom)}', canon(club), age, None,
                               [cur['c'], cur['d'], cur['s'], int(rang), None if masque else temps(tm), int(float(pts)), None if (st == '.' or info) else st]))
            elif classement and len(row) >= 8:
                cat = re.sub(r'\s+', ' ', row[1]).strip(); cats[cat] = cats.get(cat, 0) + 1
                lignes.append(('c', code, f'{row[3].strip()}, {sans_etiquette(row[4])}', canon(row[5]), [cat, cats[cat], int(float(row[6]))]))
        except ValueError:
            print(f'  ! {code}: ligne ignorée {row[:6]}', file=sys.stderr)
    return any(l[0] == 'r' for l in lignes[n0:])

def nom_club(code, connus):
    """Code de club du système longue piste -> nom complet; à défaut, un nom connu qui commence par le texte (ex. 'Gloucester')."""
    code = code.strip()
    if code in CODES: return canon(CODES[code])
    return canon(next((c for c in connus if len(code) >= 5 and norm(c).startswith(norm(code))), code))

def date_lp(nom):
    m = re.search(r'\d{4}-\d{2}-\d{2}', nom)
    if m: return m[0]
    m = re.search(r'(\d{1,2})_([^\W\d_]+)(?:_(\d{4}))?', nom)  # ex. '12_sept', '29_aout_2026'
    mois = {norm(k): v for k, v in MOIS.items()}
    if m and norm(m[2]) in mois:
        mo = mois[norm(m[2])]; an = int(m[3] or (SAISON if mo >= 8 else SAISON + 1))
        return f'{an}-{mo:02d}-{int(m[1]):02d}'

def lire_lp(cache, hors_ligne, evenements, lignes):
    """Événements longue piste (Coupe Québec, etc.): un JSON par distance et par sexe."""
    connus = {l[3] for l in lignes if l[0] == 'r'}
    liste = fetch('https://resultatsendirect.org/api/lp/getEvents', cache, hors_ligne)
    for dossier in (json.loads(liste)['list'] if liste else []):
        d = date_lp(dossier)
        if not d: print(f'  ! {dossier}: date introuvable, ignoré (ajoutez-la dans date_lp)', file=sys.stderr); continue
        q = urllib.parse.quote(dossier)
        fichiers = fetch(f'https://resultatsendirect.org/api/lp/getEventDistances?event={q}', cache, hors_ligne)
        if not fichiers: continue
        nom = re.sub(r'\s+', ' ', re.sub(r'\d{4}-\d{2}-\d{2}', '', dossier).replace('_', ' ')).strip().replace('Quebec', 'Québec')
        ev = {'code': dossier, 'nom': nom[:1].upper() + nom[1:], 'circuit': 'Longue piste', 'date': d, 'debut': d, 'fin': d,
              'fin_plus1': (date.fromisoformat(d) + timedelta(1)).isoformat(), 'type': 'LP'}
        n0 = len(lignes)
        for f in json.loads(fichiers):
            if 'Team' in f: continue  # relais: format non analysé
            brut = fetch(f'https://resultatsendirect.org/event/{q}/{urllib.parse.quote(f)}', cache, hors_ligne)
            if not brut: continue
            r = json.loads(brut)
            for c in r['tabCoureurs']:
                g = c['stCoureurGénéral']; st = c['sAnnotation'] or None
                try:   # la source peut être piratée: on n'accepte que des nombres
                    rang = None if c['nPositionFinale'] in (None, '') else int(c['nPositionFinale'])
                    tm = int(c['duFinal'])
                except (TypeError, ValueError): print(f'  ! {dossier}: ligne ignorée, rang ou temps invalide', file=sys.stderr); continue
                lignes.append(('r', dossier, g['sNomComplet'].strip(), nom_club(g['sEquipe'], connus), f"cat. {g['sCategorie']}", g['sCategorie'],
                               [c['sCourse'], f"{r['rDistance']} m", 'Finale', rang,
                                None if (st or tm <= 0) else ms(tm), 0, st]))
        if len(lignes) > n0: evenements.append(ev)

def saison(d):
    """'2026-12-05' -> '2026-2027' (la saison commence le 1er août)."""
    an = int(d[:4]); an = an if int(d[5:7]) >= 8 else an - 1
    return f'{an}-{an + 1}'

def est_gcpv(t): return bool(t) and t.lstrip().startswith(';Créé avec le logiciel GCPV')

def construire(lignes):
    """Regroupe par nom (toutes saisons confondues). Le club et l'âge sont conservés par compétition, car ils changent
    d'une saison à l'autre. Deux clubs pour un même nom dans une même compétition = homonymes: on les sépare."""
    clubs = collections.defaultdict(set)
    for l in lignes: clubs[(l[1], norm(l[2]))].add(l[3])
    ambigus = {n for (_, n), cs in clubs.items() if len(cs) > 1}
    cle = lambda l: norm(l[2]) + ('|' + norm(l[3]) if norm(l[2]) in ambigus else '')
    pers = {}
    for l in lignes:
        k = cle(l)
        if l[0] == 'r':
            _, code, nom, club, age, kc, race = l
            p = pers.setdefault(k, {'n': nom, 'e': {}})
            e = p['e'].setdefault(code, {'r': [], 'cat': None, 'cl': club, 'a': age})
            if kc: e['k'] = kc
            e['r'].append(race)
        elif k in pers and l[1] in pers[k]['e']:
            pers[k]['e'][l[1]]['cat'] = l[4]
    return sorted(pers.values(), key=lambda p: norm(p['n']))

_MOIS_ASCII = {norm(k): v for k, v in MOIS.items()}
_MOIS_ASCII.update({'fevrier': 2, 'aout': 8, 'decembre': 12})
_RE_DATE = re.compile(r'(\d{1,2})(?:er)?(?:\s*[-\u2013]\s*(\d{1,2})(?:er)?)?\s+(' + '|'.join(sorted(_MOIS_ASCII, key=len, reverse=True)) + r')\b')

def dates(nom, code=''):
    """(début, fin) d'une compétition, lus dans son nom (« 14-15 février 2026 », « 28 février au 2 mars »).
    Sans année, on prend celle du code (AAMM...). Impossible à lire: premier jour du mois du code, avec un avertissement."""
    n = norm(nom); an = re.search(r'\b(20\d\d)\b', n)
    an = int(an[1]) if an else (2000 + int(code[:2]) if code[:2].isdigit() else None)
    m = _RE_DATE.search(n)
    if m and an:
        mo = _MOIS_ASCII[m[3]]; d1 = int(m[1]); d2 = int(m[2] or m[1])
        try: return date(an, mo, d1).isoformat(), date(an, mo, max(d1, d2)).isoformat()
        except ValueError: pass
    if code[:4].isdigit():
        print(f'  ! {code}: date illisible dans « {nom.strip()} », 1er du mois du code utilisé', file=sys.stderr)
        d = f'20{code[:2]}-{code[2:4]}-01'; return d, d
    raise ValueError(f'date illisible: {nom}')

def lire_videos(cache, hors_ligne):
    """Flux RSS + mémoire des exécutions précédentes (dédoublonné par URL)."""
    vus = {}
    if os.path.exists(VIDEOS_VUS): vus = {v['u']: v for v in json.load(open(VIDEOS_VUS, encoding='utf-8'))}
    ns = {'a': 'http://www.w3.org/2005/Atom'}
    for url in FLUX:
        xml = fetch(url, cache, hors_ligne)
        if not xml: continue
        for e in ET.fromstring(xml).findall('a:entry', ns):
            u = e.find('a:link', ns).get('href')
            if not lien_permis(u): continue
            vus[u] = {'t': e.find('a:title', ns).text, 'u': u, 'd': e.find('a:published', ns).text[:10]}
    json.dump(sorted(vus.values(), key=lambda v: v['d']), open(VIDEOS_VUS, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return list(vus.values())

_MOIS_N = {norm(k) for k in MOIS}
_GENERIQUES = {'circuit', 'piste', 'longue', 'courte', 'region', 'resultats'} | _MOIS_N
def mots(s): return set(re.findall(r'[a-z0-9]+', norm(s)))

def jetons(ev):
    """Mots distinctifs d'une compétition: lieu, circuit, numéro ('#1-A' -> '1a')."""
    j = {w for w in mots(ev['nom'] + ' ' + ev['circuit']) if len(w) > 3 and w not in _GENERIQUES and not w.isdigit()}
    m = re.search(r'#(\d+)\s*-?\s*([A-Za-z])?(?![A-Za-z])', ev['nom'])
    if m and m[2]: j.add((m[1] + m[2]).lower())
    return j

_RE_JOUR = re.compile(r'\b(\d{1,2})(?:er)?\s+(' + '|'.join(sorted(_MOIS_ASCII, key=len, reverse=True)) + r')\b(?:\s+(20\d\d))?')

def jour_video(titre, ref):
    """Jour filmé, lu dans le titre (« ... - 4 oct 2026 »): date ISO, ou None. `ref` (date de publication de la vidéo, à défaut
    début de la compétition) donne l'année quand le titre n'en a pas."""
    ms = list(_RE_JOUR.finditer(norm(titre)))
    if not ms: return None
    m = ms[-1]; mo = _MOIS_ASCII[m[2]]; r = date.fromisoformat(ref)
    try:
        d = date(int(m[3]) if m[3] else r.year, mo, int(m[1]))
        if not m[3] and d > r + timedelta(1): d = date(d.year - 1, mo, int(m[1]))
    except ValueError: return None
    return d.isoformat()

def ajouter_jours(videos, evenements, publiees):
    """Ajoute `j` (jour filmé) à chaque vidéo et les trie par jour: une compétition sur deux jours a deux vidéos distinctes."""
    debut = {e['code']: e['date'] for e in evenements}
    for code, vs in videos.items():
        for v in vs:
            v['j'] = jour_video(v['t'], publiees.get(v['u']) or debut.get(code) or '2000-01-01')
            if v['j'] is None: del v['j']
        vs.sort(key=lambda v: (v.get('j', '9999'), v['t']))

def present(t, mots_titre):
    return any(w == t or (len(t) >= 6 and len(w) >= 6 and w[:6] == t[:6]) for w in mots_titre)

def associer(evenements, vids):
    """Chaque vidéo va à la compétition de même type (courte/longue piste) publiée ces jours-là dont les mots distinctifs
    apparaissent le plus dans son titre. Ex æquo ou aucun indice: pas d'association (corriger dans data/videos_manuels.json)."""
    out = collections.defaultdict(list)
    for v in vids:
        mt = norm(v['t']); mt_mots = mots(v['t'])
        lp, cp = bool(re.search(r'longue piste|\blp\b', mt)), 'courte piste' in mt
        rencontre_v = {w for w in mt_mots if re.fullmatch(r'\d+[a-z]', w)}   # « 1B » dans « Provinciale Nagano 1B - Trois-Rivières »
        elig = []
        for ev in evenements:
            if not (ev['debut'] <= v['d'] <= ev['fin_plus1']): continue
            j = jetons(ev)
            # Rencontres jumelles (provinciales 1A, 1B, 1C...): une vidéo qui nomme une rencontre ne va pas à une autre, même si
            # c'est la seule publiée (les résultats des autres peuvent manquer encore)
            rencontre_e = {w for w in j if re.fullmatch(r'\d+[a-z]', w)}
            if rencontre_v and rencontre_e and not rencontre_v & rencontre_e: continue
            if ev['type'] == 'CP' and lp: continue
            if ev['type'] == 'LP' and (cp or not (lp or (j and all(present(t, mt_mots) for t in j)))): continue
            elig.append((sum(present(t, mt_mots) for t in j), ev, bool(rencontre_e)))
        if not elig: continue
        best = max(sc for sc, _, _ in elig); gagnants = [(ev, r) for sc, ev, r in elig if sc == best]
        # seule compétition possible ce jour-là: acceptée sans indice dans le titre, sauf une rencontre A/B/C (une vidéo sans rapport,
        # comme un autre événement filmé le même jour, ne doit pas s'y accrocher)
        if len(gagnants) == 1 and (best >= 1 or (len(elig) == 1 and not gagnants[0][1])):
            out[gagnants[0][0]['code']].append({'t': v['t'], 'u': v['u']})
    return dict(out)

class _Lignes(html.parser.HTMLParser):
    """Paragraphes d'une page: liste de (texte, première adresse de lien ou None)."""
    BLOCS = {'p', 'h1', 'h2', 'h3', 'h4', 'div', 'li', 'br'}
    def __init__(self):
        super().__init__(); self.lignes = []; self._t = ''; self._u = None; self._muet = 0
    def _fin(self):
        t = re.sub(r'\s+', ' ', re.sub('[\u200b\ufeff]', '', self._t)).strip()
        if t or self._u: self.lignes.append((t, self._u))
        self._t = ''; self._u = None
    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'): self._muet += 1
        elif tag in self.BLOCS: self._fin()
        elif tag == 'a': self._u = self._u or dict(attrs).get('href')
    def handle_endtag(self, tag):
        if tag in ('script', 'style'): self._muet = max(0, self._muet - 1)
        elif tag in self.BLOCS: self._fin()
    def handle_data(self, d):
        if not self._muet: self._t += d

def dates_galerie(texte):
    """« 2026-01-31 et 2026-02-01 », « 2025-10-4 et 5 », « 2026-02-28 à 03-02 » -> (début, fin) ISO, ou None."""
    m = re.search(r'20\d\d-\d{1,2}-\d{1,2}', texte)
    if not m: return None
    an = mo = 0; js = []
    for a, b, c in re.findall(r'\b(?:(20\d\d)-)?(?:(\d{1,2})-)?(\d{1,2})\b', texte[m.start():]):
        an, mo = int(a or an), int(b or mo)
        try: js.append(date(an, mo, int(c)).isoformat())
        except ValueError: pass
    return (js[0], max(js)) if js else None

def lire_page_galeries(page):
    """Galeries d'une page de saison: [{t: titre, u: adresse, d: début, f: fin}]. Chaque compétition y est écrite sur quelques lignes:
    titre, date, (lieu), photographe, lien. Une compétition sans lien (galerie pas encore en ligne) est ignorée."""
    p = _Lignes(); p.feed(page); p._fin()
    out, titre, g = [], [], None
    for t, u in p.lignes:
        if u:
            if g and lien_permis(u) and re.match(r'https://[\w-]+\.pixieset\.com/.', u): out.append({**g, 'u': u}); g = None
            titre = []
        elif re.match(r'\W*(?:#\d+\s*:\s*)?20\d\d-\d', t) and dates_galerie(t):
            d, f = dates_galerie(t)
            if titre: g = {'t': ' '.join(titre), 'd': d, 'f': f}; titre = []
            elif g: g['f'] = max(g['f'], f)   # deux lignes de dates pour une même galerie
        elif t and not re.match(r'20\d\d$|Saison 20|[📍📸🗓]|Lien vers|Cliquer|Click|Vid[eé]o', t): titre.append(t)
    return out

def lire_galeries(cache, hors_ligne):
    """Galeries de toutes les saisons. Page illisible ou absente: on garde ce qui était déjà connu pour cette saison."""
    vues = json.load(open(GALERIES_VUES, encoding='utf-8')) if os.path.exists(GALERIES_VUES) else {}
    for s in [f'{SAISON}-{SAISON + 1}', *SAISONS_PDF]:
        page = fetch(f'{GALERIES}saison-{s}/', cache, hors_ligne, lambda t: '.pixieset.com/' in t)
        lues = lire_page_galeries(page) if page else []
        if lues: vues[s] = lues
        else: print(f'  ! {s}: page des galeries photos illisible, galeries déjà connues conservées', file=sys.stderr)
    json.dump(vues, open(GALERIES_VUES, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return [g for l in vues.values() for g in l]

def rencontres(titre):
    """Numéro et lettres d'une compétition: « Provincial #3 Rencontre C et D » -> ('3', {'c', 'd'}); « #4-AB » -> ('4', {'a', 'b'});
    « Provinciale Nagano 1 A, CPV Rimouski » -> ('1', {'a'})."""
    m = re.search(r'\b(\d{1,2})\s*-?\s*(?:rencontres?\s+)?([a-d]{1,2}(?:\s*(?:et|,|&)\s*[a-d])*)\b', norm(titre))
    return (m[1], set(re.findall(r'\b[a-d]\b', re.sub(r'\b([a-d])([a-d])\b', r'\1 \2', m[2])))) if m else None

def associer_galeries(evenements, galeries):
    """{code: [{t, u}]}. Provinciales et interrégionales: même circuit, même numéro, une lettre en commun, à deux jours près (les
    dates de la page des photos sont parfois décalées). Autres: même jour et même championnat. Une galerie peut couvrir deux
    rencontres (« A et B »). Sans correspondance sûre: pas de lien (corriger dans data/galeries_manuelles.json)."""
    out = collections.defaultdict(list)
    for ev in evenements:
        circ, r = circuit_de(ev['nom'], ev['circuit']), rencontres(ev['nom'])
        for g in galeries:
            t, marge = norm(g['t']), 2 if r else 0
            if g['f'] < (date.fromisoformat(ev['debut']) - timedelta(marge)).isoformat(): continue
            if g['d'] > (date.fromisoformat(ev['fin']) + timedelta(marge)).isoformat(): continue
            lp = bool(re.search(r'longue piste|\blp\b', t))
            if circ in ('Provincial', 'Interrégional'):
                rg = rencontres(g['t'])
                ok = circuit_de(g['t'], '') == circ and r and rg and r[0] == rg[0] and bool(r[1] & rg[1])
            elif circ == 'Coupe Jeunesse': ok = 'jeunesse' in t
            elif circ == 'Championnats québécois 10-12 ans':   # le titre ne donne pas toujours l'âge; s'il le donne, il doit concorder
                ok = 'championnat' in t and 'quebecois' in t and not lp and ('ans' not in t or bool(re.search(r'\b10\b.*\b12\s*ans', t)))
            else: ok = False
            if ok and g['u'] not in [x['u'] for x in out[ev['code']]]: out[ev['code']].append({'t': g['t'], 'u': g['u']})
    return {c: v for c, v in out.items() if v}

def lire_section(nom, distances, q_et_f=False):
    """Courses montrées par une section de galerie, d'après son nom: « Dim; Semi finale 500m F » -> {'j': 0, 'd': ['500 m'],
    'm': 'Demi-finale', 'x': 'F'}. `distances`: celles de la compétition. `q_et_f`: la galerie abrège les manches
    (« 1500m Q », « 1500m F »), donc F y veut dire finale et non femmes. Champ absent = la section ne le précise pas.
    None si la section ne correspond à aucune course (podiums, ambiance, relais, photographe...)."""
    t = norm(nom); s = {}
    if re.search(r'relais|poursuite|podium|ambiance|apercu|choix|groupe \d', t): return None
    if re.match(r'sam(edi)?\b', t): s['j'] = 6   # jours comme en JavaScript: 0 = dimanche, 6 = samedi
    elif re.match(r'dim(anche)?\b', t): s['j'] = 0
    if q_et_f: t = re.sub(r'\bq$', 'qualif', re.sub(r'\bf$', 'finale', t))
    if re.search(r'\bqual', t): s['m'] = 'Qualif.'
    elif re.search(r'\b(semi|demi)', t): s['m'] = 'Demi-finale'
    elif 'finale' in t: s['m'] = 'Finale'
    n = re.search(r'\b(\d{3,4})\s*m?\b', t)
    if 'mass start' in t: s['d'] = [d for d in distances if d.startswith('Mass start')]
    elif n:
        exact = f"{'S ' if 'super' in t else ''}{n[1]} m"   # « Super 500m »; à défaut, l'autre écriture de la même distance
        s['d'] = [exact] if exact in distances else [d for d in distances if d in (f'{n[1]} m', f'S {n[1]} m')]
    if s.get('d') == [] or not ('d' in s or 'm' in s): return None
    reste = re.sub(r'\d+\s*m\b', ' ', t)
    f, m = re.search(r'\b(f|femmes?|feminin|filles?)\b', reste), re.search(r'\b(h|m|g|hommes?|masculin|garcons?)\b', reste)
    if bool(f) != bool(m): s['x'] = 'F' if f else 'M'
    return s

def ajouter_sections(galeries, evenements, lignes):
    """Ajoute `s` à chaque galerie: ses sections qui montrent des courses précises, pour le lien direct à côté de chaque course."""
    connues = json.load(open(SECTIONS_PHOTOS, encoding='utf-8')) if os.path.exists(SECTIONS_PHOTOS) else {}
    evs, distances, absentes = {e['code']: e for e in evenements}, collections.defaultdict(set), set()
    for l in lignes:
        if l[0] == 'r': distances[l[1]].add(l[6][1])
    for code, gs in galeries.items():
        if code not in evs: continue
        e = evs[code]; un_jour = e['debut'] == e['fin']; jour = date.fromisoformat(e['debut']).isoweekday() % 7
        for g in gs:
            if g['u'] not in connues: absentes.add(g['u']); continue
            ss, q_et_f = [], any(re.search(r'\bq$', norm(n)) for n in connues[g['u']])
            for nom, fin in connues[g['u']].items():
                s = lire_section(nom, distances[code], q_et_f)
                if not s or (un_jour and s.get('j', jour) != jour): continue   # galerie de deux rencontres, une par jour
                if un_jour: s.pop('j', None)
                ss.append({'n': nom, 'u': fin, **s})
            if ss: g['s'] = ss
    for u in sorted(absentes): print(f'  ! sections de la galerie non relevées (à ajouter dans data/sections_photos.json): {u}', file=sys.stderr)

# ---------------------------------------------------------------------------------------------------------------
# Saisons passées: résultats lus dans les PDF publiés sur le site de Patinage de vitesse Québec
# ---------------------------------------------------------------------------------------------------------------
_ENT = re.compile(r'(\d+[A-Z])\s+(S\s+)?(\d+)\s*m(?:\s+m)?\s+(Qualif\.|Finale)\s+(\d+)\s+(?:(\d+):\s*(\d+\.\d+)|([A-Z][A-Z0-9-]*))(?:\s+([\d,]+)\s*pts)?')
_TETE = re.compile(r'^\s*(\d+)\s+(.+?)(?:\s+\(([^()]+)\))?\s{2,}(.+?)\s{2,}([\d,]+)\s*$')

def age_pdf(cat):
    """'12 ans Mixte' -> '12 ans'; '11-15 ans Mixte' -> '11-15 ans'; 'Sénior Mixte' -> 'Sénior'; None -> ''."""
    if not cat: return ''
    m = re.match(r'(\d+(?:-\d+)?)\s*ans', cat)
    return f'{m[1]} ans' if m else re.sub(r'\s+(Mixte|[FM])$', '', cat.strip())
_MOIS_EN = {m: i + 1 for i, m in enumerate(['january', 'february', 'march', 'april', 'may', 'june', 'july', 'august',
                                           'september', 'october', 'november', 'december'])}

def temps_pdf(m, s, lp=False):
    """('3', '02.030') -> '3:02.03'; ('0', '39.670') -> '39.67' (courte piste: centièmes; longue piste: millièmes)."""
    ent, dec = s.split('.')
    if not lp and len(dec) == 3 and dec.endswith('0'): dec = dec[:2]
    return f'{int(m)}:{ent}.{dec}' if int(m) else f'{int(ent)}.{dec}'

def type_pdf(texte):
    return 'LP' if re.search(r'longue piste', texte[:600], re.I) else 'CP'

def date_pdf(texte):
    m = re.search(r'(\d{1,2})-([A-Za-z]+)-(\d{4})', texte[:800])
    if m and m[2].lower() in _MOIS_EN:
        return date(int(m[3]), _MOIS_EN[m[2].lower()], int(m[1])).isoformat()

def lire_crystal(code, texte, lignes):
    """PDF « RÉSULTATS DE LA COMPÉTITION » (Crystal Reports): un bloc par patineur, courses en deux colonnes."""
    n0, groupe, saut, lp = len(lignes), '', 0, type_pdf(texte) == 'LP'
    manuels = json.load(open(PATINEURS_MANUELS, encoding='utf-8')) if os.path.exists(PATINEURS_MANUELS) else {}
    cur = None
    for l in texte.replace('\x0c', '').split('\n'):
        if not l.strip(): continue
        if 'RÉSULTATS DE LA COMPÉTITION' in l: saut = 2; continue   # titre + « Courte piste ... date »
        if saut: saut -= 1; continue
        m = _TETE.match(l)
        if m:
            rang, nom, cat, club, pts = m.groups()
            if not nom.strip() and code in manuels:   # nom absent du PDF, mais connu (un seul par compétition)
                x = manuels.pop(code); nom, cat, club = x['nom'], x['cat'], x['club']
            if not nom.strip():   # nom absent du PDF: ses courses ne peuvent être attribuées à personne
                print(f'  ! {code}: patineur sans nom ignoré ({groupe}, rang {rang}); à ajouter dans data/patineurs_manuels.json', file=sys.stderr); cur = None; continue
            cur = (nom.strip(), canon(club), age_pdf(cat)); cur_k = [groupe, int(rang), int(pts.replace(',', ''))]
            lignes.append(('c', code, cur[0], cur[1], cur_k)); continue
        ents = list(_ENT.finditer(l))
        if ents and cur:
            for e in ents:
                heat, s, dist, manche, rang, mi, sec, statut, pts = e.groups()
                masque = bool(statut) or (mi == '55' and sec.startswith('55.555'))
                lignes.append(('r', code, cur[0], cur[1], cur[2], None,
                               [heat, f"{'S ' if s else ''}{dist} m", 'Qualif.' if manche.startswith('Q') else 'Finale', int(rang),
                                None if masque else temps_pdf(mi, sec, lp), int(pts.replace(',', '')) if pts else 0, statut]))
        elif not ents:  # titre de groupe: « Groupe 1 féminin »
            groupe = re.sub(r'\s*(féminin|masculin)\s*$', lambda x: ' F' if x[1] == 'féminin' else ' M', l.strip())
    return any(x[0] == 'r' for x in lignes[n0:])

def lire_compilation(code, texte, lignes):
    """PDF « COMPILATION EN FONCTION DES TEMPS » (longue piste): un temps par distance, sans rang par course.
    Une distance non patinée est marquée « --- »."""
    n0, dist, sexe = len(lignes), [], ''
    fm = lambda x: temps_pdf(*x.split(':'), lp=False)
    for l in texte.replace('\x0c', '').split('\n'):
        if 'Total' in l and 'Annee' in l:
            cols = re.split(r'\s{2,}', l.strip())
            dist = [int(re.sub(r'[ ,]', '', c)) for c in cols[1:-1] if re.sub(r'[ ,]', '', c).isdigit()]
            sexe = 'F' if 'Fém' in cols[0] else 'M' if 'Masc' in cols[0] else ''; continue
        m = re.match(r'^\s*(\d+)\s+(.+?),\s*\((\d+)\s*\.?\s*([FM])?\)\s+([A-Z]{2,4})\s+(.*)$', l)
        if not (m and dist): continue
        rang, seg, age, sx, club, reste = m.groups()
        parts = re.split(r'\s{2,}', seg.strip())
        if len(parts) == 2: prenom, nom = parts
        else:  # colonne du prénom débordante: le nom est la fin du texte en majuscules
            tok = seg.split(); k = len(tok)
            while k > 1 and tok[k - 1].isupper(): k -= 1
            if k == len(tok): k = len(tok) - 1
            prenom, nom = ' '.join(tok[:k]), ' '.join(tok[k:])
        t = re.findall(r'\d+:\d{2}\.\d{2}|---', reste)
        if len(t) != len(dist) + 1:
            print(f'  ! compilation: ligne ignorée ({len(t)} colonnes au lieu de {len(dist) + 1}): {l.strip()[:80]}', file=sys.stderr); continue
        nom_c = f'{nom.strip()}, {prenom.strip()}'; club = nom_club(club, set())
        lignes.append(('c', code, nom_c, club, [f'Compilation {sx or sexe}'.strip(), int(rang), fm(t[-1]) if t[-1] != '---' else None]))
        for d, x in zip(dist, t):
            if x != '---': lignes.append(('r', code, nom_c, club, f'{age} ans', None, [None, f'{d} m', 'Finale', None, fm(x), 0, None]))
    return any(x[0] == 'r' for x in lignes[n0:])

class _Liens(html.parser.HTMLParser):
    """Liens de fichiers de la page « 20XX-20YY - Résultats » de PVQ, avec le titre de section qui les précède."""
    def __init__(self):
        super().__init__(); self.sec = ''; self.liens = []; self._h = None; self._a = None; self.actif = False
    def handle_starttag(self, tag, attrs):
        if tag in ('h1', 'h2', 'h3', 'h4'): self._h = ''
        elif tag == 'a' and self.actif:
            href = dict(attrs).get('href') or ''
            if lien_permis(href) and 'publicationsports.com/767/' in href: self._a = [href, '']
    def handle_data(self, d):
        if self._h is not None: self._h += d
        if self._a is not None: self._a[1] += d
    def handle_endtag(self, tag):
        if tag in ('h1', 'h2', 'h3', 'h4') and self._h is not None:
            self.sec = re.sub(r'\s+', ' ', self._h).strip(); self._h = None
            if re.search(r'\d{4}-\d{4}.*Résultats', self.sec): self.actif = True
        elif tag == 'a' and self._a:
            self.liens.append({'u': self._a[0], 't': re.sub(r'\s+', ' ', self._a[1]).strip(), 'sec': self.sec}); self._a = None

def telecharger_pdf(url, dossier, hors_ligne):
    chemin = os.path.join(dossier, re.sub(r'[^\w.-]', '_', url.rstrip('/').rsplit('/', 1)[-1].split('?')[0]) + '.pdf')
    if os.path.exists(chemin): return chemin, ''
    if hors_ligne: return None, 'hors ligne'
    try:
        data = telecharger(url, {'User-Agent': 'Mozilla/5.0 (Macintosh) AppleWebKit/605.1.15 Safari/605.1.15', 'Accept': 'application/pdf,*/*'}, 60)
    except Exception as e: return None, f'téléchargement impossible ({e})'
    if not data.startswith(b'%PDF'): return None, 'pas un PDF (Excel, Word ou autre)'
    open(chemin, 'wb').write(data); return chemin, ''

def texte_pdf(chemin):
    if not shutil.which('pdftotext'):
        sys.exit("pdftotext est requis pour lire les PDF. macOS: brew install poppler   (ou: conda install -c conda-forge poppler)")
    return subprocess.run(['pdftotext', '-layout', chemin, '-'], capture_output=True, text=True, timeout=120).stdout

def lire_pdfs(a, evenements, lignes):
    dossier = os.path.join(a.cache, 'pdf'); os.makedirs(dossier, exist_ok=True); rapport = []; exemples = {}
    for saison_txt, url in SAISONS_PDF.items():
        page = fetch(url, a.cache, a.hors_ligne, lambda t: '<a' in t)
        if not page: print(f'  ! {saison_txt}: page des résultats introuvable', file=sys.stderr); continue
        p = _Liens(); p.feed(page); vus = set(); liens = []
        for l in p.liens:
            if l['u'] not in vus: vus.add(l['u']); liens.append(l)
        print(f'  {saison_txt}: {len(liens)} fichiers listés sur la page de PVQ', file=sys.stderr)
        for l in liens:
            if not a.tout and not dans_perimetre(l['t'], l['sec']): continue
            if re.match(r'(Classement|Résultats? du classement)', l['t']) and not re.search(r'\d{4}-\d{2}-\d{2}', l['t']):
                continue  # classement cumulatif de fin de saison, pas une compétition
            chemin, err = telecharger_pdf(l['u'], dossier, a.hors_ligne)
            if not chemin: rapport.append((saison_txt, l, err, '')); continue
            t = texte_pdf(chemin); code = 'pdf-' + os.path.basename(chemin)[:-4]; n0 = len(lignes)
            if 'RÉSULTATS DE LA COMPÉTITION' in t: ok = lire_crystal(code, t, lignes)
            elif 'COMPILATION EN FONCTION DES TEMPS' in t: ok = lire_compilation(code, t, lignes)
            else: ok = False
            if not ok:
                del lignes[n0:]; rapport.append((saison_txt, l, 'format non reconnu', '\n'.join(t.strip().split('\n')[:8])))
                sig = re.sub(r'\W+', ' ', ' '.join(t.split()[:3])) + ('|Pos' if 'Pos' in t[:600] else '')
                if sig not in exemples: exemples[sig] = (l['t'], '\n'.join(t.split('\n')[:90]))
                continue
            nom = re.sub(r'^Résultats?\s*-?\s*', '', l['t']).strip() or l['t']
            try: debut, fin = (re.search(r'\d{4}-\d{2}-\d{2}', l['t'])[0],) * 2 if re.search(r'\d{4}-\d{2}-\d{2}', l['t']) else dates(l['t'])
            except ValueError: debut = fin = date_pdf(t)
            if not debut or saison(debut) != saison_txt:
                debut = fin = date_pdf(t) if (not debut or saison(debut) != saison_txt) else debut
            if not debut or saison(debut) != saison_txt:
                del lignes[n0:]; rapport.append((saison_txt, l, 'date introuvable ou hors saison', '')); continue
            evenements.append({'code': code, 'nom': nom, 'circuit': l['sec'], 'date': debut, 'debut': debut, 'fin': fin,
                               'fin_plus1': (date.fromisoformat(fin) + timedelta(1)).isoformat(), 'type': type_pdf(t), 'pdf': l['u']})
    # Rapports de diagnostic: gardés dans le cache, jamais publiés (ils contiennent des noms et des âges de mineurs)
    if rapport:
        with open(os.path.join(dossier, 'pdf_non_lus.txt'), 'w', encoding='utf-8') as f:
            for s, l, err, debut in rapport: f.write(f"{s} | {l['t']} | {l['sec']} | {l['u']}\n    -> {err}\n{debut}\n\n")
        print(f'  ! {len(rapport)} fichiers PDF non lus: voir {f.name}', file=sys.stderr)
    if exemples:
        with open(os.path.join(dossier, 'pdf_exemples.txt'), 'w', encoding='utf-8') as f:  # un exemple complet (90 lignes) par type de format inconnu
            for sig, (titre, extrait) in exemples.items(): f.write(f'===== {titre}\n{extrait}\n\n')

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--hors-ligne', action='store_true')
    ap.add_argument('--cache', default=os.path.join(DATA, 'cache')); ap.add_argument('--modele', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'modele.html'))
    ap.add_argument('--sortie', default=os.path.join(WEB, 'index.html')); ap.add_argument('--tout', action='store_true', help='toutes les compétitions, pas seulement le périmètre (Interrégional, Provincial, Coupe Jeunesse, Québécois 10-12 ans)')
    a = ap.parse_args()
    os.makedirs(a.cache, exist_ok=True)
    evenements, lignes, manquants = [], [], collections.defaultdict(int)
    for nom_liste in LISTES:
        liste = fetch(BASE + nom_liste, a.cache, a.hors_ligne, lambda t: t.lstrip().startswith('{'))
        try: compes = json.loads(liste)['compes'] if liste else None
        except (ValueError, KeyError): compes = None
        if compes is None:
            print(f'  ! {nom_liste}: liste introuvable ou invalide, ignorée', file=sys.stderr); continue
        for c in compes:
            if not c.get('nom') or c.get('section') == 'hide' or any(e['code'] == c['code'] for e in evenements): continue
            if not a.tout and not dans_perimetre(c['nom'], c.get('section', '')): continue
            texte = fetch(BASE + c['code'] + '.txt', a.cache, a.hors_ligne, est_gcpv)
            if not texte:  # absent, ou page d'accueil renvoyée à la place du fichier
                manquants[nom_liste] += 1; continue
            if not lire_evenement(c['code'], texte, lignes): continue  # pas (encore) de résultats
            debut, fin = dates(c['nom'], c['code']); sect = c.get('section', ''); nom = c['nom'].strip()
            evenements.append({'code': c['code'], 'nom': nom, 'circuit': sect, 'date': debut, 'debut': debut, 'fin': fin,
                               'fin_plus1': (date.fromisoformat(fin) + timedelta(1)).isoformat(),
                               'type': 'LP' if re.search(r'longue piste|\bLP\b', sect + ' ' + nom, re.I) else 'CP'})
    for l, n in manquants.items(): print(f'  ! {l}: {n} compétitions listées sans fichier de résultats en ligne', file=sys.stderr)
    lire_lp(a.cache, a.hors_ligne, evenements, lignes)
    lire_pdfs(a, evenements, lignes)
    if not a.tout:  # lire_lp lit toutes les compétitions de longue piste: on ne garde que le périmètre
        garde = {e['code'] for e in evenements if dans_perimetre(e['nom'], e['circuit'])}
        evenements = [e for e in evenements if e['code'] in garde]; lignes = [l for l in lignes if l[1] in garde]
        if not evenements: sys.exit('aucune compétition du périmètre (Interrégional, Provincial, Coupe Jeunesse, Québécois 10-12 ans) trouvée')
    if not evenements: sys.exit('aucune compétition trouvée')
    evenements.sort(key=lambda e: e['date'])
    for e in evenements: e['saison'] = saison(e['date'])
    patineurs = construire(lignes)
    vues = lire_videos(a.cache, a.hors_ligne)
    videos = associer(evenements, vues)
    if os.path.exists(os.path.join(DATA, 'videos_manuels.json')):  # {"2611cj": [{"t": "Titre", "u": "https://youtu.be/..."}]}
        videos.update(json.load(open(os.path.join(DATA, 'videos_manuels.json'), encoding='utf-8')))
    galeries = associer_galeries(evenements, lire_galeries(a.cache, a.hors_ligne))
    if os.path.exists(os.path.join(DATA, 'galeries_manuelles.json')):  # {"2611cj": [{"t": "Titre", "u": "https://..."}]}; [] = aucun lien
        galeries.update(json.load(open(os.path.join(DATA, 'galeries_manuelles.json'), encoding='utf-8')))
    ajouter_sections(galeries, evenements, lignes)
    ajouter_jours(videos, evenements, {v['u']: v['d'] for v in vues})
    for e in evenements:
        e['circ'] = circuit_de(e['nom'], e['circuit'])
        e.pop('fin_plus1'); e.pop('debut')
        if e['fin'] == e['date']: e.pop('fin')   # `fin` seulement pour les compétitions de plusieurs jours (provinciales: deux jours)
    officiels = sorted({canon(CODES[c]) for c in OFFICIELS} | {canon(c) for c in CENTRES}, key=norm)
    chronos = json.load(open(os.path.join(DATA, 'chronos.json'), encoding='utf-8')) if os.path.exists(os.path.join(DATA, 'chronos.json')) else {}  # {id_video: {code_course: seconde}}, voir chronos.py
    data = {'saisons': sorted({e['saison'] for e in evenements}, reverse=True), 'events': evenements, 'videos': videos, 'galeries': galeries, 'chronos': chronos, 'skaters': patineurs,
            'clubs': officiels}
    modele = open(a.modele, encoding='utf-8').read()
    html = generer_page(modele, data)
    open(a.sortie, 'w', encoding='utf-8').write(html)
    print(f"{len(evenements)} compétitions, {len(patineurs)} patineurs, {len(videos)} compétitions avec vidéo, {len(galeries)} avec photos -> {a.sortie}")

if __name__ == '__main__': main()
