#!/usr/bin/env python3
"""Canonical DISCO ZTF verifier, Python 3.10+ (numpy required).
Criteria/thresholds: dip threshold max(0.50 mag, 4 * max(1.4826*MAD, 0.02 mag));
>1 day; g/r dip-amplitude agreement <=0.10 mag; periodicity FAP <0.01; >=2 events
overall and >=1 per band. Insufficient required data yields review, not rejection.
"""
import argparse, csv, io, math, sys, urllib.parse, urllib.request
import numpy as np

URL='https://irsa.ipac.caltech.edu/cgi-bin/ZTF/nph_light_curves'
MIN_POINTS=10; SIGMA_FLOOR=.02; CLIP_K=3.5; CLIP_ITERATIONS=6
MIN_DEPTH=.5; DEPTH_SIGMA=4.; MAX_GAP=1.; MIN_DURATION=1.; MIN_EVENT_POINTS=2
COLOR_TOLERANCE=.1; COLOR_WINDOW=1.; LS_MAX_POINTS=800; LS_MAX_FREQ=2400; FAP_LIMIT=.01

def fetch(ra,dec,band,timeout=90):
    params={'POS':f'CIRCLE {ra} {dec} 0.0008','BANDNAME':band,'FORMAT':'CSV','BAD_CATFLAGS_MASK':'32768'}
    req=urllib.request.Request(URL+'?'+urllib.parse.urlencode(params),headers={'User-Agent':'DISCO-DSX public-data batch verifier'})
    with urllib.request.urlopen(req,timeout=timeout) as response:text=response.read().decode('utf-8','replace')
    lines=[line for line in text.splitlines() if line.strip() and not line.lstrip().startswith('#')]
    if not lines:return []
    out=[]
    for row in csv.DictReader(io.StringIO('\n'.join(lines))):
        x={k.strip().lower():v.strip() for k,v in row.items() if k}
        def val(*names):
            for name in names:
                if name in x and x[name]:
                    try:return float(x[name])
                    except (TypeError,ValueError):return None
            return None
        t=val('hmjd','mjd','jd');mag=val('mag','magpsf');err=val('magerr','sigmapsf');flags=val('catflags')
        if t is not None and mag is not None and math.isfinite(t) and math.isfinite(mag) and flags is not None and math.isfinite(flags) and (int(flags)&32768)==0:
            out.append((t,mag,err if err is not None else float('nan')))
    return sorted(out,key=lambda x:x[0])

def median(values):return float(np.median(np.asarray(values,dtype=float))) if len(values) else float('nan')

def robust_baseline(rows):
    if len(rows)<MIN_POINTS:return {'evaluable':False,'reason':f'fewer than {MIN_POINTS} valid measurements','n':len(rows)}
    retained=list(rows);center=median([x[1] for x in retained]);sigma=SIGMA_FLOOR;iterations=0
    for i in range(CLIP_ITERATIONS):
        mad=median([abs(x[1]-center) for x in retained]);sigma=max(1.4826*mad,SIGMA_FLOOR)
        next_rows=[x for x in retained if abs(x[1]-center)<=CLIP_K*sigma];iterations=i+1
        if len(next_rows)<MIN_POINTS:return {'evaluable':False,'reason':f'sigma clipping left fewer than {MIN_POINTS} points','n':len(next_rows)}
        next_center=median([x[1] for x in next_rows])
        if len(next_rows)==len(retained):retained=next_rows;center=next_center;break
        retained=next_rows;center=next_center
    sigma=max(1.4826*median([abs(x[1]-center) for x in retained]),SIGMA_FLOOR)
    return {'evaluable':True,'median':center,'sigma':sigma,'threshold':max(MIN_DEPTH,DEPTH_SIGMA*sigma),'n':len(rows),'baseline_points':len(retained),'iterations':iterations}

def detect_events(rows,base):
    threshold=base['median']+base['threshold'];events=[];run=[]
    def finish():
        if len(run)>=MIN_EVENT_POINTS:
            duration=run[-1][0]-run[0][0]
            if duration>MIN_DURATION:
                faintest=max(run,key=lambda x:x[1]);depth=max(x[1]-base['median'] for x in run)
                events.append({'start':run[0][0],'end':run[-1][0],'duration_days':duration,'depth_mag':depth,'time_of_minimum':faintest[0],'point_count':len(run),'dip_magnitudes':[x[1] for x in run]})
        run.clear()
    for point in rows:
        if point[1]<threshold:finish();continue
        if run and point[0]-run[-1][0]>MAX_GAP:finish()
        run.append(point)
    finish();return events

def sample_even(rows,limit):
    if len(rows)<=limit:return rows
    ix=np.rint(np.linspace(0,len(rows)-1,limit)).astype(int)
    return [rows[i] for i in ix]

def periodicity_test(rows,base):
    if len(rows)<20:return {'state':'not_evaluable','reason':'fewer than 20 observations','n':len(rows)}
    baseline=rows[-1][0]-rows[0][0]
    if baseline<.2:return {'state':'not_evaluable','reason':'time baseline too short','n':len(rows),'baseline_days':baseline}
    pts=sample_even(rows,LS_MAX_POINTS);n=len(pts);fmin=2./baseline;fmax=10.
    if fmax<=fmin or n<20:return {'state':'not_evaluable','reason':'frequency range or sample count insufficient','n':n,'baseline_days':baseline}
    desired=math.ceil((fmax-fmin)*baseline*5);nf=max(200,min(LS_MAX_FREQ,desired))
    times=np.asarray([x[0]-pts[0][0] for x in pts],float)
    cap=max(5*base['sigma'],.5);y=np.clip(np.asarray([x[1] for x in pts])-base['median'],-cap,cap)
    centered=y-np.median(y);variance=float(np.dot(centered,centered)/n)
    if variance<=0:return {'state':'non_periodic','reason':'zero variance after centering','n':n,'baseline_days':baseline,'peak_power':0.,'fap':1.}
    peak=0.;peak_f=0.
    for f in np.linspace(fmin,fmax,nf):
        omega=2*math.pi*float(f);angle=2*omega*times;tau=math.atan2(float(np.sin(angle).sum()),float(np.cos(angle).sum()))/(2*omega)
        phase=omega*(times-tau);co=np.cos(phase);si=np.sin(phase);cc=float(np.dot(co,co));ss=float(np.dot(si,si))
        if cc>0 and ss>0:
            power=.5*((float(np.dot(centered,co))**2/cc)+(float(np.dot(centered,si))**2/ss))/(variance*n)
            if power>peak:peak=power;peak_f=float(f)
    if peak_f<=0:return {'state':'not_evaluable','reason':'no valid Lomb-Scargle peak','n':n,'baseline_days':baseline}
    single=math.exp(-max(0.,(n-3)*peak/2));independent=max(1.,baseline*(fmax-fmin));fap=min(1.,1.-(1.-single)**independent)
    period=1./peak_f
    if baseline/period<2:return {'state':'not_evaluable','reason':'fewer than two cycles covered','n':n,'baseline_days':round(baseline,3),'period_days':round(period,5),'fap':round(fap,6),'frequencies':nf}
    return {'state':'periodic' if fap<FAP_LIMIT else 'non_periodic','period_days':round(period,5),'fap':round(fap,6),'peak_power':round(peak,6),'n':n,'baseline_days':round(baseline,3),'frequencies':nf,'method':'bounded unweighted Lomb-Scargle; approximate analytic FAP'}

def analyze_band(rows):
    base=robust_baseline(rows)
    if not base['evaluable']:return {'evaluable':False,'reason':base['reason'],'n':len(rows),'events':[],'periodicity':{'state':'not_evaluable','reason':'baseline unavailable'}}
    events=detect_events(rows,base);period=periodicity_test(rows,base)
    return {'evaluable':True,'baseline':base,'n':len(rows),'events':events,'periodicity':period,
        'median':base['median'],'sigma':base['sigma'],'threshold':base['threshold'],
        'depth':max((x[1]-base['median'] for x in rows if x[1]>=base['median']+base['threshold']),default=0.),
        'max_duration_days':max((e['duration_days'] for e in events),default=0.)}

def criterion(state,measured,threshold):return {'state':state,'measured':measured,'threshold':threshold}

def verdict(ra,dec):
    if not math.isfinite(ra) or not math.isfinite(dec) or not 0<=ra<360 or not -90<=dec<=90:return {'status':'rejected','reason':'Invalid coordinates','ra':ra,'dec':dec}
    raw={band:fetch(ra,dec,band) for band in ('g','r')};bands={b:analyze_band(raw[b]) for b in raw};g,r=bands['g'],bands['r']
    all_events=g['events']+r['events'];both=g['evaluable'] and r['evaluable']
    # Criterion 1: data in both bands is needed to reject a non-dip; a measured event passes.
    has_depth=any(bands[b]['evaluable'] and bands[b]['depth']>=bands[b]['threshold'] for b in ('g','r'))
    c1=True if has_depth else (False if both else None)
    c3=True if all_events else (False if both else None)
    c5=(len(all_events)>=2 and bool(g['events']) and bool(r['events'])) if both else None
    pairs=[]
    if both:
        for gi,ge in enumerate(g['events']):
            for ri,re in enumerate(r['events']):
                overlap=ge['start']-COLOR_WINDOW<=re['end']+COLOR_WINDOW and re['start']-COLOR_WINDOW<=ge['end']+COLOR_WINDOW
                if not overlap or ge['point_count']<2 or re['point_count']<2:continue
                ga=median([m-g['baseline']['median'] for m in ge['dip_magnitudes']]);ra_amp=median([m-r['baseline']['median'] for m in re['dip_magnitudes']]);delta=abs(ga-ra_amp)
                pairs.append({'g_event':gi+1,'r_event':ri+1,'g_amplitude_mag':round(ga,4),'r_amplitude_mag':round(ra_amp,4),'difference_mag':round(delta,4),'pass':delta<=COLOR_TOLERANCE})
    c2=(all(x['pass'] for x in pairs) if pairs else None)
    pg,pr=g['periodicity']['state'],r['periodicity']['state']
    c4=False if pg=='periodic' or pr=='periodic' else (True if pg=='non_periodic' and pr=='non_periodic' else None)
    c5=bool(c5) if c5 is not None else None
    criteria={'criterion_1_dip':c1,'criterion_2_achromatic':c2,'criterion_3_duration':c3,'criterion_4_non_periodic':c4,'criterion_5_repeated':c5}
    status='rejected' if any(v is False for v in criteria.values()) else ('accepted' if all(v is True for v in criteria.values()) else 'review')
    reasons=[]
    if c1 is False:reasons.append('criterion 1: no qualifying dip in either evaluable band')
    if c2 is False:reasons.append('criterion 2: paired g/r amplitude difference exceeds 0.10 mag')
    if c3 is False:reasons.append('criterion 3: no qualifying event longer than one day')
    if c4 is False:reasons.append('criterion 4: significant periodic signal detected')
    if c5 is False:reasons.append(f"criterion 5: insufficient repeats (g={len(g['events'])}, r={len(r['events'])})")
    measured={**criteria,'g_points':g['n'],'r_points':r['n'],'g_median':g.get('median',''),'r_median':r.get('median',''),'g_sigma':g.get('sigma',''),'r_sigma':r.get('sigma',''),'g_threshold':g.get('threshold',''),'r_threshold':r.get('threshold',''),'g_episodes':len(g['events']),'r_episodes':len(r['events']),'g_max_depth':g.get('depth',''),'r_max_depth':r.get('depth',''),'g_max_duration_days':g.get('max_duration_days',''),'r_max_duration_days':r.get('max_duration_days',''),'g_false_alarm_probability':g['periodicity'].get('fap',''),'r_false_alarm_probability':r['periodicity'].get('fap',''),'color_details':pairs,'g_periodicity':g['periodicity'],'r_periodicity':r['periodicity']}
    return {'status':status,'reason':'; '.join(reasons) if reasons else ('All five criteria passed' if status=='accepted' else 'One or more criteria are not evaluable'),'ra':ra,'dec':dec,**measured}

def main():
    p=argparse.ArgumentParser();p.add_argument('--ra',type=float);p.add_argument('--dec',type=float);p.add_argument('--input',help='CSV with ra,dec columns');p.add_argument('--output',default='verdict.csv');a=p.parse_args()
    if a.input:
        with open(a.input,encoding='utf-8-sig',newline='') as f:targets=list(csv.DictReader(f))
        results=[]
        for row in targets:
            try:results.append(verdict(float(row['ra']),float(row['dec'])))
            except Exception as exc:results.append({'ra':row.get('ra',''),'dec':row.get('dec',''),'status':'review','reason':f'{type(exc).__name__}: {exc}'})
    elif a.ra is not None and a.dec is not None:
        try:results=[verdict(a.ra,a.dec)]
        except Exception as exc:results=[{'ra':a.ra,'dec':a.dec,'status':'review','reason':f'Data retrieval or analysis error: {type(exc).__name__}: {exc}'}]
    else:p.error('provide --input or both --ra and --dec')
    fields=list(dict.fromkeys(k for row in results for k in row)) or ['ra','dec','status','reason']
    with open(a.output,'w',newline='',encoding='utf-8') as f:w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(results)
    print(f'{len(results)} result(s) written to {a.output}')
if __name__=='__main__':main()
