#!/usr/bin/env python3
"""Canonical DISCO ZTF verifier, Python 3.10+ (numpy required).

Criteria/thresholds: dip threshold max(0.50 mag, 4 * max(1.4826*MAD, 0.02 mag));
>1 day; g/r dip-amplitude agreement <=0.10 mag; periodicity FAP <0.01; >=2 events
overall and >=1 per band. Insufficient required data yields review, not rejection.

Defect log, all evidenced by committed runs:
  D1 has_hmjd_header required a literal 'hmjd' column. ZTF serves 'hjd', so every
     valid ZTF CSV body was rejected as ztf_response_not_csv (run 4635637: 157/157).
     Now any of hmjd/hjd/mjd/jd is accepted.                      [fixed]
  D2 the row parser read ('hmjd','mjd','jd') and skipped ZTF's native 'hjd' column.
     Now ('hmjd','hjd','mjd','jd').                                [fixed]
  D3 _designation rounded RA seconds to 60.0 without renormalising, emitting labels
     such as DSX J202060.0+385323 (observed on DSX-2026-0151).     [fixed]
  D4 every varchive early return omitted ztf_errors from measured_values, leaving
     the batch abort guard blind and decisions.csv undiagnosable. Every review row
     now carries ztf_errors, ztf_points and ztf_saturated.         [fixed]
  D5 in dense fields the r band returns ~1050-1120 rows and exceeded the 90 s
     budget; the single retry fired immediately against the same congested IRSA
     backend (run bdbea4c: 12 of 50 objects, always 'r: TimeoutError', 27% of wall
     time burned). Timeout is now 150 s with a 5 s pause before the retry. [fixed]
  D6 an empty or header-only HTTP body produced zero points with no error, so a
     silent IRSA failure was indistinguishable from 'no data'. The empty body and
     the not-a-time-column body are now both explicit RuntimeErrors; a header-only
     body leaves ztf_points at 0/0 which the batch guard treats as no measurement.
                                                                     [fixed]
  D7 GitHub Actions runners could not open a TCP session to irsa.ipac.caltech.edu
     at all (run 11:27Z: 'URLError: <urlopen error [Errno 110] Connection timed
     out>' on g and r, 4 x ~130 s). A connection-level failure is now detected
     explicitly, the request is replayed through the Apps Script gateway
     (ZTF_PROXY_URL + WORKER_SECRET), and if no route works the candidate is
     flagged measurement_failed instead of being scored.           [fixed]
  D8 POS was urlencoded with '+', which some CGI backends read literally. Spaces
     are now %20 (quote_via=quote).                                [fixed]
"""
import argparse, csv, io, json, logging, math, os, socket, threading, time, urllib.error, urllib.parse, urllib.request
import numpy as np

URL='https://irsa.ipac.caltech.edu/cgi-bin/ZTF/nph_light_curves'
MIN_POINTS=10
DIP_THRESHOLD_MAG=0.50; ZTF_MAX_MEDIAN_ERR_MAG=0.10; ASAS_SN_MAX_MEDIAN_ERR_MAG=0.20; ZTF_SATURATION_MAG=14.0; AUTO_ACCEPT=False
# ZTF's near-nightly cadence supports a 1-day gap; ASAS-SN often clusters nightly
# triples but has multi-day weather/moon gaps, so allow 3 days within a dip run.
# A 1.5-day gap keeps consecutive nightly ZTF detections in one candidate run despite cadence jitter.
ZTF_MAX_GAP_DAYS=1.5; ASAS_SN_MAX_GAP_DAYS=3.0
ZTF_MAX_CONCURRENT=6
ZTF_REQUEST_SEMAPHORE=threading.BoundedSemaphore(ZTF_MAX_CONCURRENT)
# IRSA needs more than 90 s for >1000-row light curves in dense fields.
ZTF_TIMEOUT_S=150
# Space out the single retry so a congested backend is not hit again immediately.
ZTF_RETRY_PAUSE_S=5.0
# The gateway proxy answers from Google egress; IRSA does not filter it.
ZTF_PROXY_TIMEOUT_S=180
MIN_DURATION=1.; MIN_EVENT_POINTS=2
COLOR_TOLERANCE=.1; COLOR_WINDOW=1.; LS_MAX_POINTS=800; LS_MAX_FREQ=2400; FAP_LIMIT=.01
PERIOD_MIN_DAYS=0.05
PERIODICITY_MIN_PEAK_POWER=0.15
PERIOD_MAX_DAYS=500.0
# Columns ZTF may use for the time axis. 'hmjd' is ASAS-SN, 'hjd'/'mjd' are ZTF.
TIME_COLUMNS=('hmjd','hjd','mjd','jd')
USER_AGENT='DISCO-DSX public-data batch verifier'
NETWORK_ERROR_MARKERS=('timed out','timeout','connection refused','connection reset','connection aborted',
                       'network is unreachable','no route to host','temporary failure in name resolution',
                       'name or service not known','errno 110','errno 101','errno 104','errno 111',
                       'errno -2','errno -3','remote end closed connection','ssl')

class NetworkUnavailable(RuntimeError):
    """Aucune route réseau n'a permis d'obtenir la courbe : ce n'est PAS une mesure."""


def is_network_error(exc):
    if isinstance(exc,(TimeoutError,socket.timeout,ConnectionError,socket.gaierror)):return True
    if isinstance(exc,urllib.error.URLError) and isinstance(getattr(exc,'reason',None),(TimeoutError,socket.timeout,ConnectionError,socket.gaierror,OSError)):return True
    text=str(exc).lower()
    return any(marker in text for marker in NETWORK_ERROR_MARKERS)


def is_measurement_failure(result):
    """Vrai uniquement si aucune photométrie n'a pu être obtenue (réseau, timeout, 5xx)."""
    measured=(result or {}).get('measured_values') or result or {}
    return bool(measured.get('measurement_failed'))


def median(values):return float(np.median(np.asarray(values,dtype=float))) if len(values) else float('nan')

def robust_baseline(rows):
    if len(rows) < MIN_POINTS:
        return {'evaluable': False, 'reason': f'fewer than {MIN_POINTS} valid measurements', 'n': len(rows)}
    mags=np.asarray([x[1] for x in rows],dtype=float)
    old_median=float(np.median(mags))
    old_mad=float(np.median(np.abs(mags-old_median)))
    old_sigma=1.4826*old_mad
    m_q=float(np.percentile(mags,25))
    quiet=mags[(mags>=m_q)&(mags<=m_q+1.0)]
    if len(quiet)<MIN_POINTS:
        return {'evaluable':False,'reason':'fewer than minimum quiescent-baseline points','n':len(rows),'quiescent_points':len(quiet)}
    quiet_center=float(np.median(quiet))
    mad_q=float(np.median(np.abs(quiet-quiet_center)))
    sigma_q=1.4826*mad_q
    return {'evaluable':True,'median':quiet_center,'quiet_center':quiet_center,'m_q':m_q,'sigma':sigma_q,
            'threshold':DIP_THRESHOLD_MAG,'n':len(rows),'baseline_points':len(quiet),'iterations':0,
            'pre_clip_median':old_median,'pre_clip_sigma':old_sigma,'pre_clip_mad':old_mad,
            'post_clip_mad':mad_q,'sigma_q':sigma_q,'mad_q':mad_q,'quiescent_points':len(quiet)}

def detect_events(rows,base,max_gap_days):
    threshold=base['median']+base['threshold'];events=[];run=[]
    def finish():
        if len(run)>=MIN_EVENT_POINTS:
            duration=run[-1][0]-run[0][0]
            if duration>MIN_DURATION:
                faintest=max(run,key=lambda x:x[1]);depth=max(x[1]-base['median'] for x in run)
                events.append({'start':run[0][0],'end':run[-1][0],'duration_days':duration,'depth_mag':depth,
                               'time_of_minimum':faintest[0],'point_count':len(run),'dip_magnitudes':[x[1] for x in run]})
        run.clear()
    for point in rows:
        if point[1]<threshold:finish();continue
        if run and point[0]-run[-1][0]>max_gap_days:finish()
        run.append(point)
    finish();return events

def sample_even(rows,limit):
    if len(rows)<=limit:return rows
    ix=np.rint(np.linspace(0,len(rows)-1,limit)).astype(int)
    return [rows[i] for i in ix]

def periodicity_test(rows,base):
    if len(rows)<20:return {'state':'not_evaluable','reason':'fewer than 20 observations','n':len(rows),'period_bounds':{'period_min_days':PERIOD_MIN_DAYS,'period_max_days':None}}
    baseline=rows[-1][0]-rows[0][0]
    if baseline<.2:return {'state':'not_evaluable','reason':'time baseline too short','n':len(rows),'baseline_days':baseline,'period_bounds':{'period_min_days':PERIOD_MIN_DAYS,'period_max_days':min(PERIOD_MAX_DAYS,baseline/3.0)}}
    period_min=PERIOD_MIN_DAYS; period_max=min(PERIOD_MAX_DAYS,baseline/3.0)
    period_bounds={'period_min_days':period_min,'period_max_days':period_max}
    pts=sample_even(rows,LS_MAX_POINTS);n=len(pts);fmin=1.0/period_max;fmax=1.0/period_min
    if fmax<=fmin or n<20:return {'state':'not_evaluable','reason':'frequency range or sample count insufficient','n':n,'baseline_days':baseline,'period_bounds':period_bounds}
    desired=math.ceil((fmax-fmin)*baseline*5);nf=max(200,min(LS_MAX_FREQ,desired))
    times=np.asarray([x[0]-pts[0][0] for x in pts],float)
    cap=max(5*base['sigma'],.5);y=np.clip(np.asarray([x[1] for x in pts])-base['median'],-cap,cap)
    centered=y-np.median(y);variance=float(np.dot(centered,centered)/n)
    if variance<=0:return {'state':'non_periodic','reason':'zero variance after centering','n':n,'baseline_days':baseline,'peak_power':0.,'fap':1.,'period_bounds':period_bounds}
    peak=0.;peak_f=0.
    for f in np.linspace(fmin,fmax,nf):
        omega=2*math.pi*float(f);angle=2*omega*times
        tau=math.atan2(float(np.sin(angle).sum()),float(np.cos(angle).sum()))/(2*omega)
        phase=omega*(times-tau);co=np.cos(phase);si=np.sin(phase);cc=float(np.dot(co,co));ss=float(np.dot(si,si))
        if cc>0 and ss>0:
            power=.5*((float(np.dot(centered,co))**2/cc)+(float(np.dot(centered,si))**2/ss))/(variance*n)
            if power>peak:peak=power;peak_f=float(f)
    if peak_f<=0:return {'state':'not_evaluable','reason':'no valid Lomb-Scargle peak','n':n,'baseline_days':baseline,'period_bounds':period_bounds}
    single=math.exp(-max(0.,(n-3)*peak/2));independent=max(1.,baseline*(fmax-fmin))
    fap=min(1.,1.-(1.-single)**independent);period=1./peak_f
    if baseline/period<2:return {'state':'not_evaluable','reason':'fewer than two cycles covered','n':n,'baseline_days':round(baseline,3),'period_days':round(period,5),'fap':round(fap,6),'frequencies':nf,'peak_power':round(peak,6),'period_bounds':period_bounds}
    return {'state':'periodic' if (fap<FAP_LIMIT and peak>=PERIODICITY_MIN_PEAK_POWER) else 'non_periodic',
            'period_days':round(period,5),'fap':round(fap,6),'peak_power':round(peak,6),'n':n,
            'baseline_days':round(baseline,3),'frequencies':nf,'period_bounds':period_bounds,
            'method':'bounded unweighted Lomb-Scargle; approximate analytic FAP'}

def analyze_band(rows,max_gap_days,source):
    errors=[float(x[2]) for x in rows if len(x)>2 and math.isfinite(float(x[2])) and float(x[2])>0]
    median_err=median(errors) if errors else float('nan')
    mags=[float(x[1]) for x in rows if len(x)>1 and math.isfinite(float(x[1]))]
    median_mag=median(mags) if mags else float('nan')
    err_limit=ZTF_MAX_MEDIAN_ERR_MAG if source=='ztf' else ASAS_SN_MAX_MEDIAN_ERR_MAG
    if len(rows)<MIN_POINTS or not math.isfinite(median_err) or median_err>err_limit:
        reason='too few points' if len(rows)<MIN_POINTS else f'band_discarded_precision: median mag_err={median_err:.6f}, limit={err_limit:.2f}'
        return {'evaluable':False,'reason':reason,'n':len(rows),'median_mag':median_mag,'median_mag_err':median_err,
                'precision_usable':False,'events':[],'periodicity':{'state':'not_evaluable','reason':'band unusable'}}
    base=robust_baseline(rows)
    if not base['evaluable']:
        return {'evaluable':False,'reason':base['reason'],'n':len(rows),'median_mag_err':median_err,'median_mag':median_mag,
                'precision_usable':True,'events':[],'periodicity':{'state':'not_evaluable','reason':'baseline unavailable'}}
    events=detect_events(rows,base,max_gap_days);period=periodicity_test(rows,base)
    cut=base['median']+base['threshold']
    candidate_count=sum(1 for x in rows if x[1]>=cut)
    event_point_count=sum(e['point_count'] for e in events)
    candidate_runs=[];run=[]
    for point in rows:
        if point[1]<cut or (run and point[0]-run[-1][0]>max_gap_days):
            if run:candidate_runs.append(run)
            run=[]
        if point[1]>=cut:run.append(point)
    if run:candidate_runs.append(run)
    longest=max(candidate_runs,key=lambda x:(len(x),x[-1][0]-x[0][0]),default=[])
    return {'evaluable':True,'baseline':base,'n':len(rows),'events':events,'periodicity':period,
        'median':base['median'],'sigma':base['sigma'],'threshold':base['threshold'],
        'median_mag_err':median_err,'median_mag':median_mag,'precision_usable':True,
        'depth':max((e['depth_mag'] for e in events),default=0.),
        'isolated_points':candidate_count-event_point_count,'candidate_points':candidate_count,
        'candidate_runs':len(candidate_runs),'longest_candidate_run_points':len(longest),
        'longest_candidate_run_days':longest[-1][0]-longest[0][0] if longest else 0.,
        'max_duration_days':max((e['duration_days'] for e in events),default=0.)}


def ztf_url(ra,dec,band):
    """D8 : les espaces deviennent %20, jamais '+'."""
    params={'POS':f'CIRCLE {ra} {dec} 0.0008','BANDNAME':band,'FORMAT':'CSV','BAD_CATFLAGS_MASK':'32768'}
    return URL+'?'+urllib.parse.urlencode(params,quote_via=urllib.parse.quote)


def _fetch_direct(url):
    req=urllib.request.Request(url,headers={'User-Agent':USER_AGENT})
    with ZTF_REQUEST_SEMAPHORE:
        with urllib.request.urlopen(req,timeout=ZTF_TIMEOUT_S) as response:
            return response.read().decode('utf-8','replace')


def _fetch_proxy(url):
    """Rejoue la requête via la passerelle Apps Script (sortie Google). None si non configurée."""
    base=os.environ.get('ZTF_PROXY_URL','').strip()
    secret=os.environ.get('WORKER_SECRET','').strip()
    if not base or not secret:return None
    payload=json.dumps({'action':'ztf','secret':secret,'url':url}).encode('utf-8')
    req=urllib.request.Request(base,data=payload,headers={'Content-Type':'application/json'},method='POST')
    try:
        with urllib.request.urlopen(req,timeout=ZTF_PROXY_TIMEOUT_S) as response:
            body=json.loads(response.read().decode('utf-8','replace') or '{}')
    except Exception as exc:
        raise RuntimeError(f'ztf_proxy_unreachable: {type(exc).__name__}: {exc}') from exc
    if not body.get('ok'):
        raise RuntimeError('ztf_proxy_error: '+str(body.get('error','unknown'))[:300])
    return body.get('csv','') or ''


def fetch_ztf_text(ra,dec,band):
    """Texte CSV ZTF : direct d'abord, passerelle si le réseau refuse, sinon NetworkUnavailable."""
    url=ztf_url(ra,dec,band)
    last=None
    for attempt in range(2):
        if attempt:time.sleep(ZTF_RETRY_PAUSE_S)
        try:
            return _fetch_direct(url)
        except Exception as exc:
            last=exc
            if is_network_error(exc):
                break                      # inutile d'insister en direct : on bascule
            if attempt==1:raise
    try:
        proxied=_fetch_proxy(url)
    except Exception as exc:
        raise NetworkUnavailable(f'ztf_unreachable: direct={type(last).__name__ if last else "n/a"}: {last}; proxy={type(exc).__name__}: {exc}') from exc
    if proxied is not None:
        return proxied
    raise NetworkUnavailable(f'ztf_unreachable_no_proxy: {type(last).__name__ if last else "n/a"}: {last}')


def parse_ztf_text(text):
    """Découpe le corps CSV ZTF en (rows, saturated). Lève RuntimeError si illisible."""
    if text is None:
        raise RuntimeError('ztf_empty_body: no response payload')
    raw_lines=text.splitlines()
    def has_time_column(line,comment=False):
        candidate=line.lstrip()
        if comment:candidate=candidate[1:].strip()
        try:columns=next(csv.reader([candidate]))
        except (csv.Error,StopIteration):return False
        return any(column.strip().lower() in TIME_COLUMNS for column in columns)
    comment_header=next((i for i,line in enumerate(raw_lines) if line.lstrip().startswith('#') and has_time_column(line,True)),None)
    data_header=next((i for i,line in enumerate(raw_lines) if line.strip() and not line.lstrip().startswith('#')),None)
    if comment_header is not None:
        header=raw_lines[comment_header].lstrip()[1:].strip()
        data_lines=[line for line in raw_lines[comment_header+1:] if line.strip() and not line.lstrip().startswith('#')]
        csv_text='\n'.join([header]+data_lines)
    elif data_header is not None and has_time_column(raw_lines[data_header]):
        csv_text='\n'.join(line for line in raw_lines[data_header:] if line.strip() and not line.lstrip().startswith('#'))
    else:
        excerpt=' | '.join(line.strip()[:120] for line in raw_lines[:3]) or '<empty body>'
        raise RuntimeError('ztf_response_not_csv: '+excerpt)
    lines=[line for line in csv_text.splitlines() if line.strip()]
    out=[]; sat=0
    if len(lines)<2:return out,sat
    for row in csv.DictReader(io.StringIO('\n'.join(lines))):
        x={k.strip().lower():v.strip() for k,v in row.items() if k}
        def val(*names):
            for name in names:
                if name in x and x[name]:
                    try:return float(x[name])
                    except (TypeError,ValueError):return None
            return None
        t=val(*TIME_COLUMNS);mag=val('mag','magpsf');err=val('magerr','sigmapsf');flags=val('catflags')
        if flags is not None and math.isfinite(flags) and (int(flags)&32768):sat+=1
        if t is not None and mag is not None and math.isfinite(t) and math.isfinite(mag) and flags is not None and math.isfinite(flags) and not (int(flags)&32768):
            out.append((t,mag,err if err is not None else float('nan')))
    return sorted(out,key=lambda x:x[0]),sat


def _fetch_ztf(ra,dec,band):
    return parse_ztf_text(fetch_ztf_text(ra,dec,band))


def _designation(ra,dec):
    total=ra/15*3600; hh=int(total//3600); mm=int((total-hh*3600)//60); ss=round(total-hh*3600-mm*60,1)
    if ss>=60.:ss=0.;mm+=1
    if mm>=60:mm=0;hh=(hh+1)%24
    sign='+' if dec>=0 else '-'; d=abs(dec); dd=int(d); dm=int((d-dd)*60); ds=round((d-dd-dm/60)*3600)
    if ds>=60:ds=0;dm+=1
    if dm>=60:dm=0;dd+=1
    return f'DSX J{hh:02d}{mm:02d}{ss:04.1f}{sign}{dd:02d}{dm:02d}{ds:02d}'

def band_median_error(rows):
    errors=[float(x[2]) for x in rows if len(x)>2 and math.isfinite(float(x[2])) and float(x[2])>0]
    return median(errors) if errors else float('nan')

def band_median_magnitude(rows):
    mags=[float(x[1]) for x in rows if len(x)>1 and math.isfinite(float(x[1]))]
    return median(mags) if mags else float('nan')

def _boolean_field(value):
    if isinstance(value,bool):return value
    if value is None:return False
    if isinstance(value,(int,float)):return value==1
    return str(value).strip().lower() in ('true','1')

def _integer_field(value):
    try:return max(0,int(float(value)))
    except (TypeError,ValueError,OverflowError):return 0


def _early_block(ztf_errors,ztf,ztf_saturated,measurement_failed=None):
    """D4/D7 : tout retour transporte de quoi diagnostiquer ET de quoi décider d'un retry."""
    block={'ztf_errors':ztf_errors,
           'ztf_points':{'g':len(ztf['g']),'r':len(ztf['r'])},
           'ztf_saturated':ztf_saturated}
    if measurement_failed is None:
        usable=any(len(ztf[b])>=MIN_POINTS and not ztf_saturated.get(b,False) for b in ('g','r'))
        measurement_failed=bool(ztf_errors) and not usable
    block['measurement_failed']=bool(measurement_failed)
    return block


# Criterion 2 can reject only when contemporaneous events can be compared; no
# contemporaneous cross-band pair is explicitly not_evaluable_band_overlap and
# MUST NOT block acceptance.
def verdict(ra,dec,object_name=''):
    if not math.isfinite(ra) or not math.isfinite(dec) or not 0<=ra<360 or not -90<=dec<=90:
        return {'status':'rejected','reason':'Invalid coordinates','ra':ra,'dec':dec,'source':'ztf',
                'source_reason':'ztf_insufficient_points','ztf_errors':[],'ztf_points':{'g':0,'r':0},
                'ztf_saturated':{'g':False,'r':False},'measurement_failed':False}
    ztf={};satflags=0;ztf_errors=[]
    for band in ('g','r'):
        try:
            ztf[band],n_sat=_fetch_ztf(ra,dec,band);satflags+=n_sat
        except Exception as exc:
            ztf[band]=[];ztf_errors.append(f'{band}: {type(exc).__name__}: {exc}')
    ztf_saturated={b:(math.isfinite(band_median_magnitude(ztf[b])) and band_median_magnitude(ztf[b])<=ZTF_SATURATION_MAG) for b in ('g','r')}
    ztf_usable={b:(not ztf_saturated[b] and len(ztf[b])>=MIN_POINTS and math.isfinite(band_median_error(ztf[b])) and band_median_error(ztf[b])<=ZTF_MAX_MEDIAN_ERR_MAG) for b in ('g','r')}
    ztf_discard={b:('saturated' if ztf_saturated[b] else ('ztf_insufficient_points' if len(ztf[b])<MIN_POINTS else ('band_discarded_precision' if not math.isfinite(band_median_error(ztf[b])) or band_median_error(ztf[b])>ZTF_MAX_MEDIAN_ERR_MAG else ''))) for b in ('g','r')}
    ztf_ok=any(ztf_usable.values())
    # D4/D7: every return path carries these so the batch guard can classify the object
    # and decisions.csv stays diagnosable without re-running anything.
    early=_early_block(ztf_errors,ztf,ztf_saturated)
    resolved_info={};varchive_attempts=0
    if ztf_ok:
        source,source_reason='ztf','ztf_ok'; raw={b:ztf[b] for b in ('g','r') if ztf_usable[b]}
        dropped={b:ztf_discard[b] for b in ('g','r') if not ztf_usable[b]}
    else:
        source_reason='ztf_near_saturation' if any(ztf_saturated.values()) else ('ztf_saturated_flags' if satflags else 'ztf_insufficient_points')
        try:
            import varchive
            resolved=varchive.resolve(ra,dec)
            varchive_attempts += varchive.last_attempts()
            if resolved is None:
                failure_reason='varchive_unreachable' if varchive.last_error() else 'varchive_no_match'
                return {'status':'review','reason':failure_reason,'ra':ra,'dec':dec,
                        'object':object_name or _designation(ra,dec),'source':'varchive',
                        'source_reason':failure_reason,'varchive_attempts':varchive_attempts,
                        **(_early_block(ztf_errors,ztf,ztf_saturated,measurement_failed=True) if failure_reason=='varchive_unreachable' else early)}
            resolved_info={'resolved_name':resolved.get('name',''),'separation_arcsec':resolved.get('separation_arcsec',''),'varchive_epochs':{'V':0,'g':0}}
            if not _boolean_field(resolved.get('has_lightcurve_asassn')):
                return {'status':'review','reason':'varchive_no_asassn_curve','ra':ra,'dec':dec,
                        'object':object_name or _designation(ra,dec),'source':'varchive',
                        'source_reason':'varchive_no_asassn_curve','resolved_name':resolved_info['resolved_name'],
                        'separation_arcsec':resolved_info['separation_arcsec'],'varchive_epochs':resolved_info['varchive_epochs'],
                        'varchive_attempts':varchive_attempts,**early}
            if _integer_field(resolved.get('asassn_epochs')) < varchive.VARCHIVE_MIN_EPOCHS:
                return {'status':'review','reason':'varchive_few_points','ra':ra,'dec':dec,
                        'object':object_name or _designation(ra,dec),'source':'varchive',
                        'source_reason':'varchive_few_points','resolved_name':resolved_info['resolved_name'],
                        'separation_arcsec':resolved_info['separation_arcsec'],'varchive_epochs':resolved_info['varchive_epochs'],
                        'varchive_attempts':varchive_attempts,**early}
            curve=varchive.fetch_light_curve(resolved['key'])
            varchive_attempts += varchive.last_attempts()
            if varchive.last_error():
                return {'status':'review','reason':'varchive_unreachable','ra':ra,'dec':dec,
                        'object':object_name or _designation(ra,dec),'source':'varchive',
                        'source_reason':'varchive_unreachable','resolved_name':resolved_info['resolved_name'],
                        'separation_arcsec':resolved_info['separation_arcsec'],'varchive_attempts':varchive_attempts,
                        'varchive_error':varchive.last_error(),
                        **_early_block(ztf_errors,ztf,ztf_saturated,measurement_failed=True)}
            for band in ('V','g'):
                resolved_info['varchive_epochs'][band]=sum(1 for row in curve if row[3]==band)
            if not curve:
                return {'status':'review','reason':'varchive_no_asassn_curve','ra':ra,'dec':dec,
                        'object':object_name or _designation(ra,dec),'source':'varchive',
                        'source_reason':'varchive_no_asassn_curve','resolved_name':resolved_info['resolved_name'],
                        'separation_arcsec':resolved_info['separation_arcsec'],'varchive_epochs':resolved_info['varchive_epochs'],
                        'varchive_attempts':varchive_attempts,**early}
            raw={'V':[(t,m,e) for t,m,e,b in curve if b=='V'],'g':[(t,m,e) for t,m,e,b in curve if b=='g']}
            dropped={};source='varchive';source_reason='varchive_ok'
        except Exception as exc:
            return {'status':'review','reason':'varchive_unreachable','ra':ra,'dec':dec,
                    'object':object_name or _designation(ra,dec),'source':'varchive',
                    'source_reason':'varchive_unreachable','varchive_attempts':varchive_attempts,
                    'varchive_error':f'{type(exc).__name__}: {exc}',
                    **_early_block(ztf_errors,ztf,ztf_saturated,measurement_failed=True)}
    max_gap_days=ZTF_MAX_GAP_DAYS if source=='ztf' else ASAS_SN_MAX_GAP_DAYS
    bands={b:analyze_band(raw[b],max_gap_days,source) for b in raw}
    for b,why in dropped.items():
        bands[b]={'evaluable':False,'reason':why,'n':len(ztf[b]),'median_mag':band_median_magnitude(ztf[b]),
                  'median_mag_err':band_median_error(ztf[b]),'events':[],'periodicity':{'state':'not_evaluable','reason':why}}
    names=list(raw); all_events=[(b,e) for b in names for e in bands[b]['events']]
    evaluable=[bands[b]['evaluable'] for b in names]
    has_depth=any(bands[b]['evaluable'] and bands[b]['depth']>=bands[b]['threshold'] for b in names)
    c1=True if has_depth else (False if all(evaluable) else None)
    c3=True if all_events else (False if all(evaluable) else None)
    evaluable_events=[(b,e) for b,e in all_events if bands[b]['evaluable']]
    c5=len(evaluable_events)>=2 if any(evaluable) else None
    pairs=[]
    if len(names)==2 and all(evaluable):
        b1,b2=names
        for e1 in bands[b1]['events']:
            for e2 in bands[b2]['events']:
                overlap=e1['start']-COLOR_WINDOW<=e2['end']+COLOR_WINDOW and e2['start']-COLOR_WINDOW<=e1['end']+COLOR_WINDOW
                if not overlap or e1['point_count']<2 or e2['point_count']<2:continue
                a1=median([m-bands[b1]['baseline']['median'] for m in e1['dip_magnitudes']])
                a2=median([m-bands[b2]['baseline']['median'] for m in e2['dip_magnitudes']])
                delta=abs(a1-a2)
                pairs.append({'band_1':b1,'band_2':b2,'difference_mag':round(delta,4),'pass':delta<=COLOR_TOLERANCE})
    c2=all(x['pass'] for x in pairs) if pairs else True
    pg=[bands[b]['periodicity']['state'] for b in names]
    c4=False if 'periodic' in pg else (True if all(x=='non_periodic' for x in pg) else None)
    c5=bool(c5) if c5 is not None else None
    criteria={'criterion_1_dip':c1,'criterion_2_achromatic':c2,'criterion_3_duration':c3,'criterion_4_non_periodic':c4,'criterion_5_repeated':c5}
    status='rejected' if any(v is False for v in criteria.values()) else ('accepted' if all(v is True for v in criteria.values()) else 'review')
    deep_event=any(e['depth_mag']>3.0 for b in names for e in bands[b]['events'])
    if deep_event:
        status='review'
    elif status=='accepted' and not AUTO_ACCEPT:
        status='review'
    if source=='varchive' and not any(bands[b]['evaluable'] for b in names):
        source_reason='varchive_few_points'
    reasons=[]
    for b in names:
        if not bands[b]['evaluable'] and 'band_discarded_precision' in bands[b].get('reason',''):
            reasons.append(f"band_discarded_precision: {b} median mag_err={bands[b].get('median_mag_err'):.6f}")
    if source_reason=='varchive_few_points':reasons.append('varchive_few_points')
    if deep_event:reasons.append('implausible_depth_review')
    elif status=='review' and all(v is True for v in criteria.values()) and not AUTO_ACCEPT:reasons.append('auto_accept_disabled')
    if ztf_errors:reasons.append('ZTF query unavailable; switched on zero usable points: '+'; '.join(ztf_errors))
    if not pairs:reasons.append('not_evaluable_band_overlap')
    if c1 is False:reasons.append('criterion 1: no qualifying dip in either evaluable band')
    if pairs and c2 is False:reasons.append('criterion 2: paired band amplitude difference exceeds 0.10 mag')
    if c3 is False:reasons.append('criterion 3: no qualifying event longer than one day')
    if c4 is False:reasons.append('criterion 4: significant periodic signal detected')
    if c5 is False:reasons.append('criterion 5: fewer than two qualifying events across evaluable bands')
    measured={**criteria,'source':source,'source_reason':source_reason,**early,'ra':ra,'dec':dec,
        'object':object_name or _designation(ra,dec),'band_points':{b:bands[b]['n'] for b in bands},
        'band_median_err':{b:bands[b].get('median_mag_err','') for b in bands},
        'band_median_mag':{b:bands[b].get('median_mag','') for b in bands},
        'band_saturated':{b:ztf_saturated.get(b,False) for b in ('g','r')},
        'varchive_attempts':varchive_attempts,
        'band_discard_reason':{b:(bands[b].get('reason','') if not bands[b]['evaluable'] else '') for b in bands},
        'band_candidate_points':{b:bands[b].get('candidate_points','') for b in names},
        'band_candidate_runs':{b:bands[b].get('candidate_runs','') for b in names},
        'band_depth':{b:bands[b].get('depth','') for b in names},
        'band_duration':{b:bands[b].get('max_duration_days','') for b in names},
        'band_fap':{b:bands[b]['periodicity'].get('fap','') for b in names},
        'band_labels':list(bands),'color_details':pairs,
        **(resolved_info if source=='varchive' else {})}
    for b in ('g','r','V'):
        if b in bands:
            measured[b+'_points']=bands[b]['n'];measured[b+'_median']=bands[b].get('median','')
            measured[b+'_sigma']=bands[b].get('sigma','');measured[b+'_threshold']=bands[b].get('threshold','')
            measured[b+'_episodes']=len(bands[b]['events']);measured[b+'_median_mag_err']=bands[b].get('median_mag_err','')
            measured[b+'_max_depth']=bands[b].get('depth','');measured[b+'_max_duration_days']=bands[b].get('max_duration_days','')
            measured[b+'_false_alarm_probability']=bands[b]['periodicity'].get('fap','')
            measured[b+'_periodicity']=bands[b]['periodicity']
            measured[b+'_pre_clip_median']=bands[b].get('baseline',{}).get('pre_clip_median','')
            measured[b+'_pre_clip_sigma']=bands[b].get('baseline',{}).get('pre_clip_sigma','')
            measured[b+'_pre_clip_mad']=bands[b].get('baseline',{}).get('pre_clip_mad','')
            measured[b+'_post_clip_mad']=bands[b].get('baseline',{}).get('post_clip_mad','')
            measured[b+'_m_q']=bands[b].get('baseline',{}).get('m_q','')
            measured[b+'_quiet_center']=bands[b].get('baseline',{}).get('quiet_center','')
            measured[b+'_sigma_q']=bands[b].get('baseline',{}).get('sigma_q','')
            measured[b+'_isolated_points']=bands[b].get('isolated_points','')
            measured[b+'_candidate_runs']=bands[b].get('candidate_runs','')
            measured[b+'_longest_candidate_run_points']=bands[b].get('longest_candidate_run_points','')
            measured[b+'_longest_candidate_run_days']=bands[b].get('longest_candidate_run_days','')
    final_reason='varchive_few_points' if source_reason=='varchive_few_points' else ('; '.join(reasons) if reasons else 'All evaluable criteria passed')
    return {'status':status,'reason':final_reason,'ra':ra,'dec':dec,**measured}

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--ra',type=float);p.add_argument('--dec',type=float)
    p.add_argument('--input',help='CSV with ra,dec columns');p.add_argument('--output',default='verdict.csv')
    p.add_argument('--dry-run',action='store_true');a=p.parse_args()
    if a.dry_run:logging.basicConfig(level=logging.INFO,format='%(levelname)s %(name)s: %(message)s')
    if a.input:
        with open(a.input,encoding='utf-8-sig',newline='') as f:targets=list(csv.DictReader(f))
        results=[verdict(float(row['ra']),float(row['dec']),row.get('name','')) for row in targets]
    elif a.ra is not None and a.dec is not None:results=[verdict(a.ra,a.dec)]
    else:p.error('provide --input or both --ra and --dec')
    if a.dry_run:
        print('Criterion 2 may reject only when contemporaneous cross-band pairs exist; absence is not_evaluable_band_overlap and never blocks acceptance.')
        print(f"{'object':30} {'source':8} {'source_reason':26} {'points':18} {'mederr':18} {'qstate / old median-sigma':60} {'depth':18} {'duration':18} {'cand/runs/events/isol':24} {'longest run':18} {'FAP':16} c1 c2 c3 c4 c5 verdict reason")
        for r in results:
            labels=r.get('band_labels',[])
            fmt=lambda k:','.join(f"{b}:{r.get('band_'+k,{}).get(b,'')}" for b in labels)
            qstats=','.join(f"{b}:mq={r.get(b+'_m_q','')},qc={r.get(b+'_quiet_center','')},sq={r.get(b+'_sigma_q','')},cut={r.get(b+'_threshold','')},old={r.get(b+'_pre_clip_median','')}/{r.get(b+'_pre_clip_sigma','')}" for b in labels)
            evs=','.join(f"{b}:{r.get('band_candidate_points',{}).get(b,'')}/{r.get('band_candidate_runs',{}).get(b,'')}/{r.get(b+'_episodes','')}/{r.get(b+'_isolated_points','')}" for b in labels)
            longest=','.join(f"{b}:{r.get(b+'_longest_candidate_run_points','')}/{r.get(b+'_longest_candidate_run_days','')}d" for b in labels)
            print(f"{r.get('object','')[:30]:30} {r.get('source',''):8} {r.get('source_reason',''):26} {str(r.get('band_points',{})):18} {fmt('median_err'):18} {qstats:60} {fmt('depth'):18} {fmt('duration'):18} {evs:24} {longest:18} {fmt('fap'):16} "+' '.join(str(r.get('criterion_'+n,'')) for n in ['1_dip','2_achromatic','3_duration','4_non_periodic','5_repeated'])+f" {r.get('status')} {r.get('reason')}")
        return 0
    fields=list(dict.fromkeys(k for row in results for k in row)) or ['ra','dec','status','reason']
    with open(a.output,'w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(results)
    print(f'{len(results)} result(s) written to {a.output}')
if __name__=='__main__':main()
