#!/usr/bin/env python3
"""Importe une table publique VizieR choisie et explicitement créditée.
Aucun catalogue/découvreur n'est deviné. Ex.: python seed.py --catalogue J/A+A/000/000 --auteur 'Nom et al. (année)' --ra-col RAJ2000 --dec-col DEJ2000
Dépendances : pip install astroquery astropy. Vérifier la référence bibliographique et les colonnes avant usage.
"""
import argparse, csv, sys
from astroquery.vizier import Vizier

def main():
 p=argparse.ArgumentParser();p.add_argument('--catalogue',required=True,help='Identifiant VizieR vérifié');p.add_argument('--auteur',required=True,help='Auteurs + année exacts, d’après l’article');p.add_argument('--ra-col',required=True);p.add_argument('--dec-col',required=True);p.add_argument('--output',default='seed.csv');p.add_argument('--limit',type=int,default=50000);a=p.parse_args()
 if not a.catalogue or not a.auteur.strip(): raise SystemExit('Identifiant et crédit bibliographique obligatoires')
 v=Vizier(columns=['**'],row_limit=a.limit)
 try: tables=v.get_catalogs(a.catalogue)
 except Exception as e: raise SystemExit('Échec VizieR : '+str(e))
 if not tables: raise SystemExit('Aucune table renvoyée : vérifiez l’identifiant VizieR.')
 # Do not merge tables blindly: pick the first table only if required columns are present.
 t=next((x for x in tables if a.ra_col in x.colnames and a.dec_col in x.colnames),None)
 if t is None: raise SystemExit('Aucune table ne contient les colonnes de coordonnées indiquées. Consultez la table VizieR puis relancez.')
 keys=['seq','id','ra','dec','creux','duree','wise','propose_par','date','statut','decouvreur_litterature']
 with open(a.output,'w',newline='',encoding='utf-8') as f:
  w=csv.DictWriter(f,fieldnames=keys);w.writeheader()
  for r in t:
   try: ra=float(r[a.ra_col]);dec=float(r[a.dec_col])
   except (ValueError,TypeError): continue
   if not(0<=ra<360 and -90<=dec<=90): continue
   w.writerow({'seq':'','id':'','ra':ra,'dec':dec,'creux':'','duree':'','wise':'','propose_par':'','date':'','statut':'à examiner','decouvreur_litterature':a.auteur})
 print(f'{sum(1 for _ in open(a.output,encoding="utf-8"))-1} lignes écrites dans {a.output}. Elles sont uniquement importées comme « à examiner » ; confirmez publication, provenance et doublons avant intégration.')
if __name__=='__main__': main()
