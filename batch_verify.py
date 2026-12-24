#!/usr/bin/env python3
"""Batch runner for DISCO queue claims. Never writes respondent emails.

Input JSON: {"items":[{"seq","id","ra","dec","submitted_by","gaia_source_id", ...}]}
Outputs decisions.csv (upsert by seq) and results.json.
catalogue.csv is READ ONLY: only Apps Script publishes an accepted record.

Limits: 500 objects per invocation, 10 concurrent objects, one retry per
object for HTTP 503/timeouts. The worker/lease owner is managed by Apps Script.
"""
import argparse, concurrent.futures, csv, json, math, os, random, socket, sys, time, urllib.request, urllib.error
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from verify import AUTO_ACCEPT, verdict
import gaia_stage

CATALOGUE_HEADER=['seq','id','ra','dec','dip_depth','dip_duration','wise_excess','submitted_by','literature_discoverer','date','status']
DECISION_HEADER=['seq','status','reason','measured_values']
RUN_OBJECT_CAP=500
MAX_WORKERS=5  # 5 max : la passerelle Apps Script limite les executions simultanees
RETRY_DELAY_SECONDS=2
PAGE_RESERVE_S=600
PROCESS_CHUNK_MAX=6
GUARD_FAILURE_RATE=0.20
SCORE_THRESHOLD=7

# Clés garanties présentes dans measured_values (contrat figé portail/Sheet).
CONTRACT_BANDS=('band_points','band_depth','band_duration','band_fap','band_median_err','band_saturated')
CONTRACT_SCALARS=('baseline_days','median_mag','dip_depth','dip_duration','ra','dec','id','submitted_by')
CONTRACT_SCORE=('stage1_criteria','stage1_score','stage1_max_score','stage1_veto_pass','stage1_candidate','stage1_reason')


def not_evaluable(reason):
    return 'not_evaluable — '+str(reason)


def as_number(value):
    """Coerce str/int/float to a finite float, or None. Empty string and text are None."""
    if value is None or isinstance(value,bool):
        return None
    try:
        x=float(value)
    except (TypeError,ValueError):
        return None
    return x if math.isfinite(x) else None


def sanitize_value(value,reason):
    """Aucune valeur nulle ou vide ne sort du script : elle devient 'not_evaluable — raison'."""
    if value is None:
        return not_evaluable(reason)
    if isinstance(value,dict):
        if not value:
            return not_evaluable(reason)
        return {k:sanitize_value(v,reason) for k,v in value.items()}
    if isinstance(value,(list,tuple)):
        return [sanitize_value(v,reason) for v in value]
    if isinstance(value,float) and not math.isfinite(value):
        return not_evaluable(reason)
    if isinstance(value,str) and not value.strip():
        return not_evaluable(reason)
    return value


def ensure_contract(measured,reason):
    """Complète measured_values pour qu'aucune clé du contrat ne soit absente."""
    for key in CONTRACT_BANDS+CONTRACT_SCALARS+CONTRACT_SCORE:
        if key not in measured:
            measured[key]=not_evaluable(reason)
    return measured


def empty_measured(reason,extra=None):
    """measured_values complet pour un candidat non mesurable (erreur réseau, abort…)."""
    measured={key:not_evaluable(reason) for key in CONTRACT_BANDS+CONTRACT_SCALARS}
    measured['stage1_criteria']=[]
    measured['stage1_score']=0
    measured['stage1_max_score']=10
    measured['stage1_veto_pass']=False
    measured['stage1_candidate']=False
    measured['stage1_reason']=reason
    if extra:
        measured.update(extra)
    return measured


def read_csv(path, expected=None):
    """Lit un CSV. `expected` = colonnes MINIMALES requises, pas une liste exacte.

    catalogue.csv est en v2 (20 colonnes) alors que le contrat de ce script date
    de la v1 (11 colonnes). Exiger l'égalité stricte faisait planter tout le run :
    'catalogue.csv header must be [...]' (panne du 24/12, avant toute mesure).
    Tout fichier qui CONTIENT les colonnes attendues est accepté ; une colonne
    manquante reste une erreur explicite.
    """
    p=Path(path)
    if not p.exists(): return []
    with p.open(newline='',encoding='utf-8-sig') as f:
        reader=csv.DictReader(f)
        if expected and reader.fieldnames:
            missing=[c for c in expected if c not in reader.fieldnames]
            if missing:
                raise ValueError(f'{p} : colonnes manquantes {missing} (trouvées {reader.fieldnames})')
        return list(reader)


def write_csv_atomic(path, header, rows):
    p=Path(path); tmp=p.with_suffix(p.suffix+'.tmp')
    with tmp.open('w',newline='',encoding='utf-8') as f:
        writer=csv.DictWriter(f,fieldnames=header,extrasaction='ignore',lineterminator='\n')
        writer.writeheader(); writer.writerows(rows)
    os.replace(tmp,p)


def is_transient(exc):
    if isinstance(exc,HTTPError): return exc.code==503 or exc.code==504
    if isinstance(exc,URLError): return isinstance(exc.reason,(TimeoutError,socket.timeout)) or 'timed out' in str(exc.reason).lower()
    return isinstance(exc,(TimeoutError,socket.timeout)) or 'timed out' in str(exc).lower()


def reason_from_result(r):
    failures=[]
    if r.get('criterion_1_dip') is False: failures.append(f"criterion 1: no qualifying dip (g depth={r.get('g_max_depth')}, threshold={r.get('g_threshold')}; r depth={r.get('r_max_depth')}, threshold={r.get('r_threshold')})")
    if r.get('criterion_2_achromatic') is False: failures.append('criterion 2: chromatic amplitudes ('+str(r.get('color_details',''))+')')
    if r.get('criterion_3_duration') is False: failures.append('criterion 3: no event longer than one day')
    if r.get('criterion_4_non_periodic') is False: failures.append(f"criterion 4: periodic signal (g FAP={r.get('g_false_alarm_probability')}, r FAP={r.get('r_false_alarm_probability')})")
    if r.get('criterion_5_repeated') is False: failures.append(f"criterion 5: insufficient repeats (g={r.get('g_episodes')}, r={r.get('r_episodes')})")
    if not failures and r.get('reason'): failures.append(str(r['reason']))
    return '; '.join(failures) if failures else ('All five criteria passed' if r.get('status')=='accepted' else 'One or more criteria could not be evaluated')


STAGE1_CRITERIA = [
    {'id':1,'name':'Dip depth (VETO)','threshold':'maximum dip depth >= 0.50 mag'},
    {'id':2,'name':'Event duration (VETO)','threshold':'maximum event duration > 1.00 day'},
    {'id':3,'name':'Non-periodic (VETO)','threshold':'both band FAP values >= 0.01'},
    {'id':4,'name':'Repeated events','threshold':'at least 2 events total and at least 1 in each band'},
    {'id':5,'name':'Usable cadence','threshold':'at least 10 valid points in both g and r'},
    {'id':6,'name':'Achromatic paired event','threshold':'at least one contemporaneous pair; amplitude difference <= 0.10 mag'},
    {'id':7,'name':'Photometric precision','threshold':'median magnitude error <= 0.10 mag in both g and r'},
    {'id':8,'name':'Unsaturated measurements','threshold':'neither g nor r band flagged saturated'},
    {'id':9,'name':'Complete ZTF retrieval','threshold':'no ZTF band retrieval errors'},
    {'id':10,'name':'Period-search coverage','threshold':'at least 20 valid points in both g and r'},
]


def stage1_score(analysis):
    m={k:v for k,v in analysis.items() if k not in ('status','reason','ra','dec')}
    depths=m.get('band_depth') or {}; durations=m.get('band_duration') or {}; faps=m.get('band_fap') or {}
    points=m.get('band_points') or {}; errors=m.get('band_median_err') or {}; saturated=m.get('band_saturated') or {}
    max_depth=max([x for x in (as_number(v) for v in depths.values()) if x is not None],default=None)
    max_duration=max([x for x in (as_number(v) for v in durations.values()) if x is not None],default=None)
    d1=max_depth is not None and max_depth>=0.50
    d2=max_duration is not None and max_duration>1.0
    fap_values=[as_number(faps.get(b)) for b in ('g','r')]
    d3=all(x is not None and x>=0.01 for x in fap_values)
    episodes={b:(as_number(m.get(b+'_episodes')) or 0) for b in ('g','r')}
    pcounts={b:(as_number(points.get(b)) or 0) for b in ('g','r')}
    d4=sum(episodes.values())>=2 and all(episodes[b]>=1 for b in ('g','r'))
    d5=all(pcounts[b]>=10 for b in ('g','r'))
    color_pairs=m.get('color_details') or []
    d6=any(bool(pair.get('pass')) and as_number(pair.get('difference_mag')) is not None and as_number(pair.get('difference_mag'))<=0.10 for pair in color_pairs)
    err_values=[as_number(errors.get(b)) for b in ('g','r')]
    d7=all(x is not None and x<=0.10 for x in err_values)
    # d8 : un critere non mesurable n'est jamais un succes (sinon +1 point offert).
    d8=bool(saturated) and all(b in saturated and not bool(saturated.get(b)) for b in ('g','r'))
    # d9 : une source absente vaut 'ztf' — le seul chemin de données de ce script.
    d9=(str(m.get('source') or 'ztf')=='ztf') and not bool(m.get('ztf_errors'))
    d10=all(pcounts[b]>=20 for b in ('g','r'))
    passed=[d1,d2,d3,d4,d5,d6,d7,d8,d9,d10]
    entries=[]
    values=[max_depth,max_duration,{'g':faps.get('g'),'r':faps.get('r')},episodes,points,color_pairs,errors,saturated,m.get('ztf_errors'),points]
    for spec,ok,value in zip(STAGE1_CRITERIA,passed,values):
        entries.append({'id':spec['id'],'name':spec['name'],'pass':bool(ok),
                        'measured':sanitize_value(value,spec['name']+' not measured'),
                        'threshold':spec['threshold']})
    veto_pass=all(passed[i] for i in (0,1,2))
    score=sum(passed)
    candidate=bool(veto_pass and score>=SCORE_THRESHOLD)
    m.update({'stage1_criteria':entries,'stage1_score':score,'stage1_max_score':10,
              'stage1_veto_pass':veto_pass,'stage1_candidate':candidate})
    if max_depth is not None: m.setdefault('dip_depth',round(max_depth,4))
    if max_duration is not None: m.setdefault('dip_duration',round(max_duration,4))
    return m,score,veto_pass


def verify_item(item):
    seq=str(item['seq'])
    last_error=None
    # ÉTAGE 1 — Gaia d'abord : rapide, tout le ciel, brillant, sans token.
    # Jamais bloquant : si Gaia est indisponible, la cascade continue vers ZTF.
    try:
        gaia=gaia_stage.measure(item.get('ra'),item.get('dec'),item.get('gaia_source_id',''))
    except Exception as exc:                                   # noqa: BLE001
        gaia={'gaia_ok':False,'gaia_status':'unavailable','gaia_score':0,'gaia_max_score':7,
              'gaia_reason':'gaia_stage: '+str(exc)[:120],'gaia_criteria':[]}
    for attempt in range(2):
        try:
            analysis=verdict(float(item['ra']),float(item['dec']))
            measured,score,veto_pass=stage1_score(analysis)
            measured.update({'gaia_source_id':item.get('gaia_source_id',''),'id':item.get('id',''),
                             'submitted_by':item.get('submitted_by',''),
                             'ra':float(item['ra']),'dec':float(item['dec'])})
            failed_veto=[x['name'] for x in measured['stage1_criteria'][:3] if not x['pass']]
            # Aucune mesure obtenue (reseau, timeout, 5xx) => retry : jamais un rejet.
            if measured.get('measurement_failed'):
                status='retry'
                reason='Measurement unavailable, candidate re-queued: '+'; '.join(str(e) for e in (measured.get('ztf_errors') or []))[:300]
            else:
                status='review' if measured['stage1_candidate'] else 'rejected'
                reason=('Stage 1 review candidate: score '+str(score)+'/10; human decision required.' if status=='review' else
                        ('Veto failed: '+', '.join(failed_veto) if not veto_pass else f'Stage 1 score below {SCORE_THRESHOLD}/10.'))
            # ÉTAGE 2 — ZTF a parlé : on fusionne Gaia et on pose UN badge.
            measured.update(gaia_stage.merge_fields(gaia))
            ztf_failed=bool(measured.get('measurement_failed'))
            measured['badge']=gaia_stage.badge(gaia,score,veto_pass,ztf_failed)
            if ztf_failed and gaia.get('gaia_ok'):
                # Gaia confirme, ZTF n'a pas pu mesurer : revue humaine, jamais un rejet.
                status='review'
                reason='Gaia only (ZTF unavailable): Gaia '+str(gaia.get('gaia_score'))+'/6 criteria; human decision required.'
            elif measured['badge']=='contested' and gaia.get('gaia_ok'):
                # Gaia confirme un dip profond que ZTF ne voit pas (dip antérieur à 2018,
                # hors fenêtre ZTF). Ce n'est PAS un rejet : un humain tranche.
                status='review'
                reason=('ZTF and Gaia disagree: Gaia '+str(gaia.get('gaia_score'))+'/6 with depth '
                        +str(round(float(gaia.get('gaia_range_g') or 0),2))+' mag, ZTF score '
                        +str(score)+'/10 over '+(str((measured.get('band_points') or {}).get('g','?')))
                        +' g points; human decision required.')
            measured['stage1_reason']=reason
            ensure_contract(measured,'not provided by analysis')
            return {'seq':seq,'id':item.get('id',''),'ra':item['ra'],'dec':item['dec'],
                    'submitted_by':item.get('submitted_by',''),'status':status,
                    'reason':reason,'measured_values':measured}
        except Exception as exc:
            last_error=exc
            if attempt==0 and is_transient(exc):
                time.sleep(RETRY_DELAY_SECONDS)
                continue
            break
    reason=f'IRSA/data retrieval error after one retry where applicable: {type(last_error).__name__}: {last_error}'
    measured=empty_measured(reason,{'error_type':type(last_error).__name__,'error':str(last_error),
                                    'measurement_failed':True,
                                    'id':item.get('id',''),'submitted_by':item.get('submitted_by',''),
                                    'ra':item.get('ra',''),'dec':item.get('dec','')})
    measured.update(gaia_stage.merge_fields(gaia))
    ztf_failed=True
    measured['badge']=gaia_stage.badge(gaia,0,False,ztf_failed)
    status=gaia_stage.resolve_status(gaia,ztf_failed,'retry')
    if status=='review':
        reason='Gaia only (ZTF unavailable): Gaia '+str(gaia.get('gaia_score'))+'/6 criteria; human decision required.'
    measured['stage1_reason']=reason
    return {'seq':seq,'id':item.get('id',''),'ra':item.get('ra',''),'dec':item.get('dec',''),
            'submitted_by':item.get('submitted_by',''),'status':status,
            'reason':('Measurement unavailable, candidate re-queued: '+reason) if status=='retry' else reason,
            'measured_values':measured}


def max_numeric(a,b):
    vals=[]
    for x in (a,b):
        num=as_number(x)
        if num is not None: vals.append(num)
    return max(vals) if vals else ''


def angular_sep_arcsec(ra1,dec1,ra2,dec2):
    rad=math.pi/180; d1,d2=dec1*rad,dec2*rad; dra=(ra1-ra2)*rad
    h=math.sin((d2-d1)/2)**2+math.cos(d1)*math.cos(d2)*math.sin(dra/2)**2
    return 2*math.asin(math.sqrt(min(1,max(0,h))))*206264.806247


def merge_outputs(results,decisions_path,catalogue_path='catalogue.csv'):
    """Annote les résultats avec catalogue.csv (LECTURE SEULE) et écrit decisions.csv.

    catalogue.csv n'est JAMAIS écrit ici : seul Apps Script publie un record accepted.
    """
    catalogue=read_csv(catalogue_path,CATALOGUE_HEADER)
    decisions=read_csv(decisions_path,DECISION_HEADER)
    decision_by_seq={str(r['seq']):r for r in decisions}
    cat_by_seq={str(r['seq']):r for r in catalogue}
    for result in results:
        if result['status']!='accepted':
            continue
        seq=str(result['seq'])
        same_seq=cat_by_seq.get(seq)
        if same_seq:
            if same_seq.get('ra') and same_seq.get('dec') and angular_sep_arcsec(float(result['ra']),float(result['dec']),float(same_seq['ra']),float(same_seq['dec']))>3.0:
                result['status']='review'
                result['reason']+='; record-number collision with a different catalogue position; manual investigation required'
            else:
                result['measured_values']['catalogue_record_number']=seq
                result['measured_values']['id']=same_seq.get('id','')
            continue
        duplicate=next((row for row in catalogue if row.get('ra') and row.get('dec') and
            angular_sep_arcsec(float(result['ra']),float(result['dec']),float(row['ra']),float(row['dec']))<=3.0),None)
        if duplicate:
            result['reason'] += f"; positional duplicate within 3 arcsec of {duplicate.get('seq')} ({duplicate.get('id')}); no duplicate catalogue row added"
            result['measured_values']['catalogue_record_number']=duplicate.get('seq','')
            result['measured_values']['id']=duplicate.get('id','')
    for result in results:
        decision_by_seq[str(result['seq'])]={'seq':str(result['seq']),'status':result['status'],
            'reason':result['reason'],'measured_values':json.dumps(result['measured_values'],sort_keys=True,separators=(',',':'))}
    write_csv_atomic(decisions_path,DECISION_HEADER,list(decision_by_seq.values()))


def write_decisions_only(results,decisions_path):
    decisions=read_csv(decisions_path,DECISION_HEADER)
    decision_by_seq={str(row['seq']):row for row in decisions}
    for result in results:
        decision_by_seq[str(result['seq'])]={'seq':str(result['seq']),'status':result['status'],
            'reason':result['reason'],'measured_values':json.dumps(result['measured_values'],sort_keys=True,separators=(',',':'))}
    write_csv_atomic(decisions_path,DECISION_HEADER,list(decision_by_seq.values()))


def gateway_post(url,body,timeout=30):
    data=json.dumps(body).encode('utf-8')
    req=urllib.request.Request(url,data=data,headers={'Content-Type':'application/json'},method='POST')
    try:
        with urllib.request.urlopen(req,timeout=timeout) as response:
            status=response.status
            text=response.read().decode('utf-8','replace')
    except urllib.error.HTTPError as exc:
        status=exc.code
        text=exc.read().decode('utf-8','replace')
    try:
        payload=json.loads(text)
    except Exception:
        payload={'ok':False,'error':'Gateway returned non-JSON response','body':text}
    return status,payload,text


def result_failure(result):
    """Échec de mesure réel. Les compteurs de bande peuvent être du texte : on les convertit."""
    measured=result.get('measured_values') or {}
    points=measured.get('ztf_points') or measured.get('band_points') or {}
    g=as_number(points.get('g'))
    r=as_number(points.get('r'))
    no_usable_ztf=((g is None or g<=0) and (r is None or r<=0) and bool(measured.get('ztf_errors')))
    varchive_unreachable=(measured.get('source')=='varchive' and measured.get('source_reason')=='varchive_unreachable')
    return no_usable_ztf or varchive_unreachable


def error_band_counts(results):
    counts={'g':0,'r':0}
    for result in results:
        errors=(result.get('measured_values') or {}).get('ztf_errors') or []
        if isinstance(errors,str):
            errors=[errors]
        for error in errors:
            text=str(error).lower()
            if text.startswith('g:'):counts['g']+=1
            elif text.startswith('r:'):counts['r']+=1
    return counts


def aborted_result(item):
    reason='ztf_throttled_abort'
    return {'seq':str(item.get('seq','')),'id':item.get('id',''),'ra':item.get('ra',''),'dec':item.get('dec',''),
            'submitted_by':item.get('submitted_by',''),'status':'retry','reason':reason,
            'measured_values':empty_measured('not started after ztf_throttled_abort',
                                             {'abort_guard':'not_started_after_ztf_throttled_abort',
                                              'measurement_failed':True,
                                              'id':item.get('id',''),'ra':item.get('ra',''),'dec':item.get('dec',''),
                                              'submitted_by':item.get('submitted_by','')})}


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--batch',help='Optional local batch JSON; if omitted, drain the authenticated queue gateway')
    p.add_argument('--catalogue',default='catalogue.csv')
    p.add_argument('--decisions',default='decisions.csv')
    p.add_argument('--results',default='results.json')
    p.add_argument('--max-objects',type=int,default=0,help='0 means unlimited; queue determines work')
    p.add_argument('--workers',type=int,default=10)
    p.add_argument('--claim-page',type=int,default=100)
    p.add_argument('--budget-minutes',type=float,default=270)
    a=p.parse_args()
    if a.workers<1:raise ValueError('--workers must be positive')
    if a.max_objects<0:raise ValueError('--max-objects must be zero (unlimited) or positive')
    a.claim_page=max(1,min(int(a.claim_page),2000))
    a.workers=min(a.workers,MAX_WORKERS)
    if a.budget_minutes<=0:raise ValueError('--budget-minutes must be positive')
    started=time.monotonic();deadline=started+a.budget_minutes*60
    gateway=os.environ.get('GATEWAY_URL','').strip()
    secret=os.environ.get('WORKER_SECRET','').strip()
    local_items=None
    if a.batch:
        with open(a.batch,encoding='utf-8') as f:local_items=json.load(f).get('items',[])
    elif not gateway or not secret:
        raise RuntimeError('GATEWAY_URL and WORKER_SECRET are required when --batch is not supplied')
    completed_total=0;claimed_total=0;released_total=0;unfinished_total=0
    stop_reason='queue empty';guard_next=50;abort_guard=False
    all_results=[];page_sizes=[];decisions={'accepted':0,'review':0,'rejected':0,'retry':0}
    failure_count=0;checked_count=0;checked_failures=0
    while True:
        if a.max_objects and claimed_total>=a.max_objects:
            stop_reason='target reached';break
        if time.monotonic()>=deadline-PAGE_RESERVE_S:
            stop_reason='time budget';break
        if local_items is not None:
            if claimed_total>=len(local_items):
                stop_reason='queue empty';break
            limit=min(a.claim_page,len(local_items)-claimed_total)
            page=local_items[claimed_total:claimed_total+limit]
        else:
            remaining=(a.max_objects-claimed_total) if a.max_objects else a.claim_page
            limit=min(a.claim_page,remaining)
            status,claim,raw=gateway_post(gateway,{'action':'claim','secret':secret,'owner':'github-actions','limit':limit})
            if status<200 or status>=300 or not claim.get('ok'):
                print(f'Claim failed: HTTP {status}; response={raw}')
                raise SystemExit(1)
            page=claim.get('items') or []
            claimed_count=int(claim.get('count',len(page)) or 0)
            if claimed_count==0 or not page:
                stop_reason='queue empty';break
        page_sizes.append(len(page));claimed_total+=len(page)
        page_results=[];leftovers=[];abort_this_page=False
        cursor=0
        while cursor<len(page):
            if time.monotonic()>=deadline:
                leftovers.extend(page[cursor:]);break
            until_guard=guard_next-completed_total
            chunk_size=min(PROCESS_CHUNK_MAX,a.workers,len(page)-cursor,until_guard if until_guard>0 else PROCESS_CHUNK_MAX)
            chunk=page[cursor:cursor+chunk_size]
            cursor+=len(chunk)
            with concurrent.futures.ThreadPoolExecutor(max_workers=chunk_size) as pool:
                futures={pool.submit(verify_item,item):item for item in chunk}
                for future in concurrent.futures.as_completed(futures):
                    item=futures[future]
                    try:result=future.result()
                    except Exception as exc:
                        result={'seq':str(item.get('seq','')),'id':item.get('id',''),'ra':item.get('ra',''),'dec':item.get('dec',''),
                                'submitted_by':item.get('submitted_by',''),'status':'retry',
                                'reason':f'worker_exception, candidate re-queued: {type(exc).__name__}: {exc}',
                                'measured_values':empty_measured(f'worker_exception: {type(exc).__name__}: {exc}',
                                                                 {'measurement_failed':True,
                                                                  'id':item.get('id',''),'ra':item.get('ra',''),'dec':item.get('dec',''),
                                                                  'submitted_by':item.get('submitted_by','')})}
                    page_results.append(result);all_results.append(result);completed_total+=1
                    if result['status'] in decisions:decisions[result['status']]+=1
                    if result_failure(result):failure_count+=1
                    if completed_total==guard_next:
                        rate=failure_count/completed_total
                        bands=error_band_counts(all_results)
                        print(f'ABORT_GUARD check completed={completed_total} failures={failure_count} rate={rate:.1%} threshold=20%')
                        checked_count=completed_total;checked_failures=failure_count
                        if rate>GUARD_FAILURE_RATE:
                            abort_guard=True;abort_this_page=True
                        guard_next+=50
            if abort_this_page:
                leftovers.extend(page[cursor:])
                break
        if abort_guard:
            stubs=[aborted_result(item) for item in leftovers]
            page_results.extend(stubs);all_results.extend(stubs)
            for row in stubs:decisions['retry']+=1
            stop_reason='abort guard';leftovers=[]
        # Persist decisions (catalogue.csv reste intact) and complete once for this claimed page.
        merge_outputs(page_results,a.decisions,a.catalogue)
        if local_items is None:
            completion=[{k:r.get(k) for k in ('seq','status','reason','measured_values')} for r in page_results]
            status,out,raw=gateway_post(gateway,{'action':'complete','secret':secret,'owner':'github-actions','results':completion})
            if status<200 or status>=300 or not out.get('ok'):
                print(f'Complete failed: HTTP {status}; full response body: {raw}')
                raise SystemExit(1)
            completed_seqs=set(str(x) for x in out.get('completed',[]))
            unfinished_total+=max(0,len(completion)-len(completed_seqs))
            if leftovers:
                seqs=[str(item.get('seq','')) for item in leftovers]
                status,out,raw=gateway_post(gateway,{'action':'release','secret':secret,'owner':'github-actions','seqs':seqs,'reason':'time budget'})
                if not out.get('ok') and 'Unknown action' in str(out.get('error','')):
                    print('WARNING: gateway does not support release; untouched rows remain leased and will be re-offered after lease expiry.')
                elif not out.get('ok'):
                    print(f'WARNING: release failed HTTP {status}; response={raw}; untouched rows remain leased for expiry recovery.')
                else:
                    released_total+=len(out.get('released',[]))
        else:
            released_total+=len(leftovers)
        if leftovers and not abort_guard:
            unfinished_total+=len(leftovers)
            stop_reason='time budget'
        if abort_guard:break
        if leftovers:break
        if local_items is not None and claimed_total>=len(local_items):
            stop_reason='queue empty';break
    # Write all run results for inspection; CSV writers above preserve the established schemas.
    with open(a.results,'w',encoding='utf-8') as f:
        json.dump({'results':[{k:r.get(k) for k in ('seq','status','reason','measured_values')} for r in all_results]},f,ensure_ascii=False,indent=2)
    rate=(checked_failures/checked_count) if checked_count else 0.0
    bands=error_band_counts(all_results)
    page_text=' + '.join(str(n) for n in page_sizes) if page_sizes else '0'
    drained=stop_reason=='queue empty'
    print(f'Claim pages: {page_text} = {sum(page_sizes)}   (queue drained: {"yes" if drained else "no"})')
    print(f'Time budget: {a.budget_minutes:g} min (workflow hard limit 300)')
    print('STOP reason: '+stop_reason)
    print(f'Completed: {completed_total}   Released back to queue: {released_total}   Claimed but unfinished: {unfinished_total}')
    print(f"Decisions: accepted={decisions['accepted']} review={decisions['review']} rejected={decisions['rejected']} retry={decisions['retry']}")
    print(f'Failure rate: {rate:.1%} ({checked_failures}/{checked_count})  g:{bands["g"]} r:{bands["r"]}')
    return 0


if __name__=='__main__': main()
