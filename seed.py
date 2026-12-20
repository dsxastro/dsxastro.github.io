#!/usr/bin/env python3
"""Importe une table publique VizieR choisie et explicitement créditée.
Aucun catalogue/découvreur n'est deviné. Example: python seed.py --catalogue J/A+A/000/000 --auteur 'Nom et al. (année)' --ra-col RAJ2000 --dec-col DEJ2000
Dépendances : pip install astroquery astropy. Vérifier la référence bibliographique et les colonnes avant usage.
"""
import argparse, csv, sys
from astroquery.vizier import Vizier

def main():
 p=argparse.ArgumentParser();p.add_argument('--catalogue',required=True,help='Identifiant VizieR vérifié');p.add_argument('--auteur',required=True,help='Exact author list and year from the paper');p.add_argument('--ra-col',required=True);p.add_argument('--dec-col',required=True);p.add_argument('--output',default='seed.csv');p.add_argument('--limit',type=int,default=50000);a=p.parse_args()
 if not a.catalogue or not a.auteur.strip(): raise SystemExit('Identifiant et crédit bibliographique obligatoires')
 v=Vizier(columns=['**'],row_limit=a.limit)
 try: tables=v.get_catalogs(a.catalogue)
 except Exception as e: raise SystemExit('Échec VizieR : '+str(e))
 if not tables: raise SystemExit('No table returned; check the VizieR identifier.')
 # Do not merge tables blindly: pick the first table only if required columns are present.
 t=next((x for x in tables if a.ra_col in x.colnames and a.dec_col in x.colnames),None)
 if t is None: raise SystemExit('Aucune table ne contient les coordinate columns provided. Consultez la table VizieR puis relancez.')
 keys=['seq','id','ra','dec','dip_depth','dip_duration','wise_excess','submitted_by','literature_discoverer','date','status']
 with open(a.output,'w',newline='',encoding='utf-8') as f:
  w=csv.DictWriter(f,fieldnames=keys);w.writeheader()
  for r in t:
   try: ra=float(r[a.ra_col]);dec=float(r[a.dec_col])
   except (ValueError,TypeError): continue
   if not(0<=ra<360 and -90<=dec<=90): continue
   w.writerow({'seq':'','id':'','ra':ra,'dec':dec,'dip_depth':'','dip_duration':'','wise_excess':'','submitted_by':'','literature_discoverer':a.auteur,'date':'','status':'review'})
 print(f'{sum(1 for _ in open(a.output,encoding="utf-8"))-1} rows written to {a.output}. Rows are imported only as review candidates; verify publication, provenance, and duplicates before merging.')
if __name__=='__main__': main()
