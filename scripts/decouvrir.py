#!/usr/bin/env python3
"""Diagnostic: où sont les fichiers de résultats de 2025-2026 sur resultatsendirect.org ?

Usage:  python3 decouvrir.py      (dans le dossier de collecte.py, avec cache/resultatsendirect.org_gcpvsync_compes2526.json)
Montre, pour quelques compétitions, ce que le serveur répond à chaque adresse possible, puis essaie toutes les compétitions
à l'adresse qui fonctionne. Les vrais fichiers trouvés sont enregistrés dans cache/ (collecte.py les utilise).
"""
import concurrent.futures, json, os, re, sys, urllib.request

CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'cache')

H = 'https://resultatsendirect.org/'
MODELES = ['gcpvsync/{c}.txt', 'gcpvsync/2526/{c}.txt', 'gcpvsync/2025-2026/{c}.txt', 'gcpvsync/archives/{c}.txt',
           'gcpvsync/archive/{c}.txt', 'gcpvsync/{c}.json', 'gcpvsync/{c}', '{c}.txt', 'event/{c}.txt']
ECHANTILLON = ['2510prov1a', '2511jeunesse', '2512inter2a', '2603qc']

def get(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'patinage-site'}), timeout=20) as r:
            return r.status, r.headers.get('Content-Type', ''), r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e: return e.code, '', ''
    except Exception as e: return 0, '', str(e)[:80]

def vrai(t): return t.lstrip().startswith(';') and 'GCPV' in t[:200]

def main():
    os.makedirs(CACHE, exist_ok=True)
    comp = json.load(open(os.path.join(CACHE, 'resultatsendirect.org_gcpvsync_compes2526.json'), encoding='utf-8'))['compes']
    codes = [c['code'] for c in comp if c.get('nom') and c.get('section') != 'hide']
    print('--- Réponses du serveur (code HTTP, type, taille, début) ---')
    gagnant = None
    for c in ECHANTILLON:
        for m in MODELES:
            st, ct, t = get(H + m.format(c=c))
            ok = vrai(t)
            print(f'{"OK " if ok else "   "}{m.format(c=c):38} {st} {ct[:22]:22} {len(t):7}  {t[:50]!r}')
            if ok and not gagnant: gagnant = m
    print('\\nAdresse qui fonctionne:', gagnant)
    if not gagnant: return print('Aucun fichier de résultats de 2025-2026 trouvé. Envoyez-moi cette sortie.')
    def un(c):
        st, ct, t = get(H + gagnant.format(c=c)); return c, vrai(t), t
    n = 0
    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        for c, ok, t in ex.map(un, codes):
            if ok:
                n += 1; open(os.path.join(CACHE, f'resultatsendirect.org_gcpvsync_{c}.txt'), 'w', encoding='utf-8').write(t)
    print(f'{n} fichiers sur {len(codes)} enregistrés dans cache/. Relancez ensuite: python3 collecte.py --hors-ligne')

if __name__ == '__main__': main()
