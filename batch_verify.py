#!/usr/bin/env python3
"""Batch runner for DISCO queue claims. Never writes respondent emails.
Input JSON: {"items":[{"seq","id","ra","dec","submitted_by","gaia_source_id", ...}]}
Outputs decisions.csv (upsert by seq), accepted-only catalogue.csv, results.json.
Limits: 500 objects per invocation, 10 concurrent objects, one retry per
object for HTTP 503/timeouts. The worker/lease owner is managed by Apps Script.
"""
import argparse, concurrent.futures, csv, json, math, os, random, socket, sys, time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from verify import AUTO_ACCEPT, verdict

CATALOGUE_HEADER=['seq','id','ra','dec','dip_depth','dip_duration','wise_excess','submitted_by','literature_discoverer','date','status']
DECISION_HEADER=['seq','status','reason','measured_values']
RUN_OBJECT_CAP=500
MAX_WORKERS=10
RETRY_DELAY_SECONDS=2

def read_csv(path, expected=None):
    p=Path(path)
    if not p.exists(): return []
    with p.open(newline='',encoding='utf-8-sig') as f:
        reader=csv.DictReader(f)
        if expected and reader.fieldnames!=expected: raise ValueError(f'{p} header must be {expected}')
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

def verify_item(item):
    seq=str(item['seq'])
    if item.get('precheck_status') in ('rejected','review'):
        state=item['precheck_status']
        measured={'gaia_matches':0 if state=='rejected' else None,'gaia_source_id':'','gaia_check':'failed' if state=='review' else 'no_source'}
        return {'seq':seq,'id':item.get('id',''),'ra':item.get('ra',''),'dec':item.get('dec',''),
                'submitted_by':item.get('submitted_by',''),'status':state,
                'reason':item.get('precheck_reason') or ('No Gaia DR3 source within 3 arcseconds' if state=='rejected' else 'Gaia DR3 lookup unavailable'),
                'measured_values':measured,'catalogue_row':None}
    last_error=None
    for attempt in range(2):
        try:
            analysis=verdict(float(item['ra']),float(item['dec']))
            measured={k:v for k,v in analysis.items() if k not in ('status','reason','ra','dec')}
            measured.update({'gaia_source_id':item.get('gaia_source_id',''),'id':item.get('id','')})
            status=analysis['status']
            if status=='accepted' and not AUTO_ACCEPT:
                status='review';analysis['status']='review';analysis['reason']='auto_accept_disabled'
            row=None
            if status=='accepted':
                row={'seq':seq,'id':item.get('id',''),'ra':item['ra'],'dec':item['dec'],
                     'dip_depth':max_numeric(analysis.get('g_max_depth'),analysis.get('r_max_depth')),
                     'dip_duration':max_numeric(analysis.get('g_max_duration_days'),analysis.get('r_max_duration_days')),
                     'wise_excess':'','submitted_by':item.get('submitted_by',''),
                     'literature_discoverer':'','date':datetime.now(timezone.utc).date().isoformat(),'status':'accepted'}
            return {'seq':seq,'id':item.get('id',''),'ra':item['ra'],'dec':item['dec'],
                    'submitted_by':item.get('submitted_by',''),'status':status,
                    'reason':reason_from_result(analysis),'measured_values':measured,'catalogue_row':row}
        except Exception as exc:
            last_error=exc
            if attempt==0 and is_transient(exc):
                time.sleep(RETRY_DELAY_SECONDS)
                continue
            break
    return {'seq':seq,'id':item.get('id',''),'ra':item.get('ra',''),'dec':item.get('dec',''),
            'submitted_by':item.get('submitted_by',''),'status':'review',
            'reason':f'IRSA/data retrieval error after one retry where applicable: {type(last_error).__name__}: {last_error}',
            'measured_values':{'error_type':type(last_error).__name__,'error':str(last_error)},'catalogue_row':None}

def max_numeric(a,b):
    vals=[]
    for x in (a,b):
        try:
            if x not in (None,'') and math.isfinite(float(x)): vals.append(float(x))
        except (ValueError,TypeError): pass
    return max(vals) if vals else ''

def angular_sep_arcsec(ra1,dec1,ra2,dec2):
    rad=math.pi/180; d1,d2=dec1*rad,dec2*rad; dra=(ra1-ra2)*rad
    h=math.sin((d2-d1)/2)**2+math.cos(d1)*math.cos(d2)*math.sin(dra/2)**2
    return 2*math.asin(math.sqrt(min(1,max(0,h))))*206264.806247

def merge_outputs(results,catalogue_path,decisions_path):
    catalogue=read_csv(catalogue_path,CATALOGUE_HEADER)
    decisions=read_csv(decisions_path,DECISION_HEADER)
    decision_by_seq={str(r['seq']):r for r in decisions}
    cat_by_seq={str(r['seq']):r for r in catalogue}
    accepted=[r for r in results if r['status']=='accepted']
    for result in accepted:
        seq=str(result['seq'])
        same_seq=cat_by_seq.get(seq)
        if same_seq:
            if same_seq.get('ra') and same_seq.get('dec') and angular_sep_arcsec(float(result['ra']),float(result['dec']),float(same_seq['ra']),float(same_seq['dec']))>3.0:
                result['status']='review'; result['reason']+='; record-number collision with a different catalogue position; manual investigation required'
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
        elif seq not in cat_by_seq:
            row=result.get('catalogue_row')
            if row: catalogue.append(row);cat_by_seq[seq]=row
    for result in results:
        decision_by_seq[str(result['seq'])]={'seq':str(result['seq']),'status':result['status'],
            'reason':result['reason'],'measured_values':json.dumps(result['measured_values'],sort_keys=True,separators=(',',':'))}
    write_csv_atomic(catalogue_path,CATALOGUE_HEADER,catalogue)
    write_csv_atomic(decisions_path,DECISION_HEADER,list(decision_by_seq.values()))

def write_decisions_only(results,decisions_path):
    decisions=read_csv(decisions_path,DECISION_HEADER)
    decision_by_seq={str(row['seq']):row for row in decisions}
    for result in results:
        decision_by_seq[str(result['seq'])]={'seq':str(result['seq']),'status':result['status'],
            'reason':result['reason'],'measured_values':json.dumps(result['measured_values'],sort_keys=True,separators=(',',':'))}
    write_csv_atomic(decisions_path,DECISION_HEADER,list(decision_by_seq.values()))

def aborted_result(item):
    return {'seq':str(item.get('seq','')),'id':item.get('id',''),'ra':item.get('ra',''),'dec':item.get('dec',''),
            'submitted_by':item.get('submitted_by',''),'status':'review','reason':'ztf_throttled_abort',
            'measured_values':{'abort_guard':'not_started_after_ztf_throttled_abort'},'catalogue_row':None}

def main():
    p=argparse.ArgumentParser();p.add_argument('--batch',required=True);p.add_argument('--catalogue',default='catalogue.csv');p.add_argument('--decisions',default='decisions.csv');p.add_argument('--results',default='results.json');p.add_argument('--max-objects',type=int,default=RUN_OBJECT_CAP);p.add_argument('--workers',type=int,default=MAX_WORKERS);a=p.parse_args()
    if not 1<=a.workers<=MAX_WORKERS: p.error(f'--workers must be between 1 and {MAX_WORKERS}')
    with open(a.batch,encoding='utf-8') as f: payload=json.load(f)
    items=payload.get('items',[])
    if len(items)>min(a.max_objects,RUN_OBJECT_CAP): p.error(f'batch exceeds hard cap of {min(a.max_objects,RUN_OBJECT_CAP)} objects')
    results=[];abort_guard=False;guard_checked=False
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as pool:
        for offset in range(0,len(items),50):
            chunk=items[offset:offset+50]
            futures={pool.submit(verify_item,item):item for item in chunk}
            completed_chunk=[]
            for future in concurrent.futures.as_completed(futures):
                try:
                    completed_chunk.append(future.result())
                except Exception as exc:
                    item=futures[future]
                    completed_chunk.append({'seq':str(item.get('seq','')),'id':item.get('id',''),'ra':item.get('ra',''),'dec':item.get('dec',''),
                        'submitted_by':item.get('submitted_by',''),'status':'review','reason':f'worker_exception: {type(exc).__name__}: {exc}',
                        'measured_values':{'error_type':type(exc).__name__,'error':str(exc)},'catalogue_row':None})
            results.extend(completed_chunk)
            if not guard_checked and len(results)>=50:
                guard_checked=True
                first_fifty=results[:50]
                throttled=sum(bool((result.get('measured_values') or {}).get('ztf_errors')) for result in first_fifty)
                if throttled/50>0.20:
                    abort_guard=True
                    print(f'ABORT_GUARD triggered={throttled} reason=ztf_errors>{20}% after 50 completed objects')
                    results.extend(aborted_result(item) for item in items[50:])
                    break
    results.sort(key=lambda x:x['seq'])
    if abort_guard:
        write_decisions_only(results,a.decisions)
    else:
        merge_outputs(results,a.catalogue,a.decisions)
    # Respondent email is intentionally excluded from all result files and the API callback.
    with open(a.results,'w',encoding='utf-8') as f: json.dump({'results':[{k:r[k] for k in ('seq','status','reason','measured_values')} for r in results]},f,ensure_ascii=False,indent=2)
    print(json.dumps({'processed':len(results),'accepted':sum(r['status']=='accepted' for r in results),'review':sum(r['status']=='review' for r in results),'rejected':sum(r['status']=='rejected' for r in results)}))
if __name__=='__main__': main()
