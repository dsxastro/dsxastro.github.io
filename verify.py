#!/usr/bin/env python3
"""Vérification ZTF. Python 3.10+ ; pip install numpy astropy.
Exemple : python verify.py --ra 167.28500 --dec 0.70733 --output verdict.csv
Automated exploratory assessment only; not scientific confirmation.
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
        return {'status':'rejected','reason':'Invalid coordinates','ra':ra,'dec':dec}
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
    crit={'criterion_1_dip':c1,'criterion_2_achromatic':c2,'criterion_3_duration':c3,'criterion_4_non_periodic':c4,'criterion_5_repeated':c5}
    if not c1 or not c3 or not c5 or c2 is False or c4 is False: status='rejected'
    elif all(v is True for v in crit.values()): status='accepted'
    else: status='review'
    result={'status':status,'ra':ra,'dec':dec,**crit,'g_points':a['g']['n'],'r_points':a['r']['n'],'g_median':a['g']['median'],'r_median':a['r']['median'],'g_sigma':a['g']['sigma'],'r_sigma':a['r']['sigma'],'g_threshold':a['g']['threshold'],'r_threshold':a['r']['threshold'],'g_episodes':len(a['g']['episodes']),'r_episodes':len(a['r']['episodes']),'g_max_depth':a['g']['depth'],'r_max_depth':a['r']['depth'],'g_false_alarm_probability':a['g']['fap'],'r_false_alarm_probability':a['r']['fap'],'color_details':'; '.join(color_details),'reason':'Color or periodicity not evaluable' if status=='review' else ''}
    return result

def main():
    p=argparse.ArgumentParser(); p.add_argument('--ra',type=float); p.add_argument('--dec',type=float); p.add_argument('--input',help='CSV with ra,dec columns; verify each row'); p.add_argument('--output',default='verdict.csv'); args=p.parse_args()
    if args.input:
        with open(args.input,encoding='utf-8-sig',newline='') as f: targets=list(csv.DictReader(f))
        results=[]
        for row in targets:
            try: results.append(verdict(float(row['ra']),float(row['dec'])))
            except Exception as e: results.append({'ra':row.get('ra',''),'dec':row.get('dec',''),'status':'review','reason':f'{type(e).__name__}: {e}'})
    elif args.ra is not None and args.dec is not None:
        try: results=[verdict(args.ra,args.dec)]
        except Exception as e: results=[{'status':'review','ra':args.ra,'dec':args.dec,'reason':f'Data retrieval or analysis error: {type(e).__name__}: {e}'}]
    else: p.error('provide --input or both --ra and --dec')
    fields=list(dict.fromkeys(k for r in results for k in r)) or ['ra','dec','status','reason']
    with open(args.output,'w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader(); w.writerows(results)
    print(f'{len(results)} result(s) written to {args.output}')
if __name__=='__main__': main()
