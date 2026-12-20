#!/usr/bin/env python3
"""Vérification ZTF. Python 3.10+ ; pip install numpy astropy.
Exemple : python verify.py --ra 167.28500 --dec 0.70733 --output verdict.csv
Attention : évaluation automatisée exploratoire, non confirmation scientifique.
"""
import argparse, csv, io, math, sys, urllib.parse, urllib.request
from collections import defaultdict
import numpy as np
from astropy.timeseries import LombScargle

URL = 'https://irsa.ipac.caltech.edu/cgi-bin/ZTF/nph_light_curves'

def fetch(ra, dec, band):
    query = urllib.parse.urlencode({'POS':f'CIRCLE {ra} {dec} 0.0008','BANDNAME':band,'FORMAT':'CSV','BAD_CATFLAGS_MASK':'32768'})
    req=urllib.request.Request(URL+'?'+query, headers={'User-Agent':'DISCO-DSX public-data checker'})
    with urllib.request.urlopen(req, timeout=90) as res: text=res.read().decode('utf-8','replace')
    lines=[x for x in text.splitlines() if x.strip() and not x.lstrip().startswith('#')]
    if not lines: return []
    rows=[]
    for row in csv.DictReader(io.StringIO('\n'.join(lines))):
        low={k.strip().lower():v.strip() for k,v in row.items() if k}
        def val(*names):
            for n in names:
                if n in low and low[n]: return float(low[n])
            return None
        t=val('hmjd','mjd','jd'); mag=val('mag','magpsf'); err=val('magerr','sigmapsf')
        flags=val('catflags')
        if t is not None and mag is not None and math.isfinite(t) and math.isfinite(mag) and (flags is None or (int(flags) & 32768)==0):
            rows.append((t,mag,err if err is not None else float('nan')))
    return rows

def groups(points):
    pts=sorted(points); out=[]
    for p in pts:
        if not out or p[0]-out[-1][-1][0] > 1.0: out.append([p])
        else: out[-1].append(p)
    return [g for g in out if len(g)>1 and g[-1][0]-g[0][0] > 1.0]

def assess_band(rows):
    if len(rows)<2: return {'n':len(rows),'median':'','sigma':'','threshold':'','episodes':[],'depth':'','periodic':None,'fap':''}
    a=np.array(rows,float); med=float(np.median(a[:,1])); mad=float(np.median(np.abs(a[:,1]-med)))
    sigma=max(1.4826*mad,0.02); threshold=max(0.5,4*sigma)
    dips=[tuple(x) for x in a if x[1]>=med+threshold]
    eps=groups(dips); depth=float(max([x[1]-med for x in dips],default=0))
    periodic=None; fap=''
    if len(a)>=10 and np.ptp(a[:,0])>0:
        try:
            # Search periods 0.1 d to half the observing baseline; test at least two covered cycles.
            baseline=float(np.ptp(a[:,0])); minf=2.0/baseline; maxf=10.0
            if maxf>minf:
                ls=LombScargle(a[:,0],a[:,1]-med,dy=np.where(np.isfinite(a[:,2])&(a[:,2]>0),a[:,2],1.0), fit_mean=True, center_data=False)
                freq,power=ls.autopower(minimum_frequency=minf,maximum_frequency=maxf,samples_per_peak=5)
                i=int(np.argmax(power)); period=1.0/float(freq[i]); fap=float(ls.false_alarm_probability(power[i]))
                covered=baseline/period >= 2.0
                periodic=bool(fap<0.01 and covered)
        except Exception: periodic=None
    return {'n':len(a),'median':med,'sigma':sigma,'threshold':threshold,'episodes':eps,'depth':depth,'periodic':periodic,'fap':fap}

def verdict(ra,dec):
    if not math.isfinite(ra) or not math.isfinite(dec) or not 0<=ra<360 or not -90<=dec<=90:
        return {'verdict':'rejeté','raison':'coordonnées invalides','ra':ra,'dec':dec}
    data={b:fetch(ra,dec,b) for b in ('g','r')}
    a={b:assess_band(data[b]) for b in data}
    total=sum(len(a[b]['episodes']) for b in a)
    # Criterion 1: no qualifying downward-in-flux excursion in either band -> reject (upward flares are not dips).
    c1=any(a[b]['depth'] and a[b]['depth']>=a[b]['threshold'] for b in a)
    c3=any(any(e[-1][0]-e[0][0]>1 for e in a[b]['episodes']) for b in a)
    c5=total>=2 and all(len(a[b]['episodes'])>=1 for b in a)
    # Color is evaluable only where each band has >=2 observations in a common dip window.
    color_tests=[]; color_details=[]
    for b in ('g','r'):
        for e in a[b]['episodes']:
            lo,hi=e[0][0]-1, e[-1][0]+1
            other=[x for x in data['r' if b=='g' else 'g'] if lo<=x[0]<=hi]
            if len(e)>=2 and len(other)>=2:
                amp_b=max(x[1] for x in e)-a[b]['median']
                amp_o=max(x[1] for x in other)-a['r' if b=='g' else 'g']['median']
                color_tests.append(abs(amp_b-amp_o)<=0.1)
                color_details.append(f'{b}:{amp_b:.3f}/{amp_o:.3f} delta={abs(amp_b-amp_o):.3f}')
    evaluable=bool(color_tests); c2=all(color_tests) if evaluable else None
    periodic_values=[a[b]['periodic'] for b in ('g','r')]
    c4=False if any(v is True for v in periodic_values) else (True if all(v is False for v in periodic_values) else None)
    crit={'c1_creux':c1,'c2_achromatique':c2,'c3_duree':c3,'c4_non_periodique':c4,'c5_repetition':c5}
    if not c1 or not c3 or not c5 or c2 is False or c4 is False: status='rejeté'
    elif all(v is True for v in crit.values()): status='retenu'
    else: status='à examiner'
    result={'verdict':status,'ra':ra,'dec':dec,**crit,'points_g':a['g']['n'],'points_r':a['r']['n'],'mediane_g':a['g']['median'],'mediane_r':a['r']['median'],'sigma_g':a['g']['sigma'],'sigma_r':a['r']['sigma'],'seuil_g':a['g']['threshold'],'seuil_r':a['r']['threshold'],'episodes_g':len(a['g']['episodes']),'episodes_r':len(a['r']['episodes']),'profondeur_max_g':a['g']['depth'],'profondeur_max_r':a['r']['depth'],'fap_g':a['g']['fap'],'fap_r':a['r']['fap'],'details_couleur':'; '.join(color_details),'raison':'couleur ou périodicité non évaluable' if status=='à examiner' else ''}
    return result

def main():
    p=argparse.ArgumentParser(); p.add_argument('--ra',type=float); p.add_argument('--dec',type=float); p.add_argument('--input',help='CSV contenant ra,dec ; vérifie chaque ligne'); p.add_argument('--output',default='verdict.csv'); args=p.parse_args()
    if args.input:
        with open(args.input,encoding='utf-8-sig',newline='') as f: targets=list(csv.DictReader(f))
        results=[]
        for row in targets:
            try: results.append(verdict(float(row['ra']),float(row['dec'])))
            except Exception as e: results.append({'ra':row.get('ra',''),'dec':row.get('dec',''),'verdict':'à examiner','raison':f'{type(e).__name__}: {e}'})
    elif args.ra is not None and args.dec is not None:
        try: results=[verdict(args.ra,args.dec)]
        except Exception as e: results=[{'verdict':'à examiner','ra':args.ra,'dec':args.dec,'raison':f'erreur de récupération/analyse : {type(e).__name__}: {e}'}]
    else: p.error('fournir --input ou les deux options --ra et --dec')
    fields=list(dict.fromkeys(k for r in results for k in r)) or ['ra','dec','verdict','raison']
    with open(args.output,'w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(results)
    print(f'{len(results)} verdict(s) — fichier : {args.output}')
if __name__=='__main__': main()
