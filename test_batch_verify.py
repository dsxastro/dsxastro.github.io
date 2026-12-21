import csv
import json
import batch_verify as batch
import verify

CAT=['seq','id','ra','dec','dip_depth','dip_duration','wise_excess','submitted_by','literature_discoverer','date','status']
DEC=['seq','status','reason','measured_values']

def test_rerun_is_idempotent(tmp_path,monkeypatch):
    c=tmp_path/'catalogue.csv';d=tmp_path/'decisions.csv'
    c.write_text(','.join(CAT)+'\n',encoding='utf-8');d.write_text(','.join(DEC)+'\n',encoding='utf-8')
    result={'seq':'TEST-ONLY-SEQ','id':'TEST-ONLY-NOT-A-SKY-OBJECT','ra':167.28500,'dec':0.70733,'submitted_by':'Test Name','status':'accepted','reason':'All criteria passed','measured_values':{'software_fixture':True},'catalogue_row':dict(zip(CAT,['TEST-ONLY-SEQ','DSX J110908.4+004226',167.28500,0.70733,'',2.0,'','Test Name','','2026-12-20','accepted']))}
    batch.merge_outputs([dict(result)],c,d);batch.merge_outputs([dict(result)],c,d)
    with c.open(newline='') as f: assert len(list(csv.DictReader(f)))==1
    with d.open(newline='') as f: assert len(list(csv.DictReader(f)))==1

def test_precheck_rejection_does_not_call_irsa(monkeypatch):
    monkeypatch.setattr(batch,'verdict',lambda *_: (_ for _ in ()).throw(AssertionError('must not call verifier')))
    out=batch.verify_item({'seq':'TEST-PRECHECK','id':'TEST-ONLY','ra':167.28500,'dec':0.70733,'precheck_status':'rejected','precheck_reason':'No Gaia source'})
    assert out['status']=='rejected' and 'No Gaia source' in out['reason']

def test_one_retry_then_review_on_transient_error(monkeypatch):
    calls=[]
    def failing(*_):
        calls.append(1); raise TimeoutError('read timed out')
    monkeypatch.setattr(batch,'verdict',failing);monkeypatch.setattr(batch.time,'sleep',lambda _:None)
    out=batch.verify_item({'seq':'TEST-RETRY','id':'TEST-ONLY','ra':167.28500,'dec':0.70733})
    assert len(calls)==2 and out['status']=='review'

def test_empty_photometry_is_review_not_rejection(monkeypatch):
    monkeypatch.setattr(verify,'fetch',lambda *_:[])
    out=verify.verdict(167.28500,0.70733)
    assert out['status']=='review'
    assert out['criterion_1_dip'] is None and out['criterion_2_achromatic'] is None

def test_parallelism_and_batch_limit():
    assert batch.MAX_WORKERS<=4 and batch.RUN_OBJECT_CAP==50

def test_provisional_accept_cannot_write_catalogue(tmp_path):
    c=tmp_path/'catalogue.csv';d=tmp_path/'decisions.csv'
    c.write_text(','.join(CAT)+'\n',encoding='utf-8');d.write_text(','.join(DEC)+'\n',encoding='utf-8')
    provisional={'seq':'TEST-PROVISIONAL','id':'TEST-ONLY','ra':167.285,'dec':0.707,'submitted_by':'Test','status':'provisional-accept','reason':'Fallback accepted provisionally','measured_values':{'provisional':True},'catalogue_row':{'seq':'TEST-PROVISIONAL'}}
    batch.merge_outputs([provisional],c,d)
    with c.open(newline='') as f: assert list(csv.DictReader(f))==[]
    with d.open(newline='') as f: row=list(csv.DictReader(f))[0]
    assert row['status']=='provisional-accept' and json.loads(row['measured_values'])['provisional'] is True
