/* DISCO / DSX — Google Apps Script bound to response Sheet.
 * Extensions > Apps Script. Keep TEST=true until all checks pass.
 * Script Properties: GITHUB_TOKEN, GITHUB_OWNER=dsxastro, GITHUB_REPO=dsxastro.github.io,
 * GITHUB_BRANCH=main, PROJECT_EMAIL=dsx.catalogue@gmail.com.
 */
const TEST = true;
const CSV_PATH = 'catalogue.csv';
const HEADER = ['seq','id','ra','dec','dip_depth','dip_duration','wise_excess','submitted_by','literature_discoverer','date','status'];
function onFormSubmit(e) {
  const nv=e.namedValues||{};
  const val=(label)=>String((nv[label]||[''])[0]).trim();
  const ra=Number(val('RA (degrees)')), dec=Number(val('Dec (degrees)'));
  const submittedBy=val('Email address');
  if (!Number.isFinite(ra)||!Number.isFinite(dec)||ra<0||ra>=360||dec< -90||dec>90) {
    return notify_(submittedBy,'DSX submission — invalid coordinates','Coordinates are invalid. Check RA (0 to <360 degrees) and Dec (-90 to +90 degrees).');
  }
  let result;
  try { result=quickCheck_(ra,dec); }
  catch(err) { result={status:'review',summary:'ZTF data retrieval failed: '+err.message}; }
  const report={ra:ra,dec:dec,status:result.status,summary:result.summary,criteria:result.criteria||{}};
  const msg='Provisional automated result: '+report.status+'\n'+report.summary+'\nThis is not a scientific confirmation. Run verify.py for the complete five-criterion assessment.';
  if(TEST) Logger.log(JSON.stringify({action:'email',to:submittedBy,body:msg,report:report})); else notify_(submittedBy,'DSX submission — provisional result',msg);
  if(result.status!=='rejected') {
    if(TEST) Logger.log(JSON.stringify({action:'would_commit_as_a_examiner',report:report}));
    else commitCandidate_(report,submittedBy);
  }
}
function quickCheck_(ra,dec) {
  const bands={};
  ['g','r'].forEach(b=>{
    const url='https://irsa.ipac.caltech.edu/cgi-bin/ZTF/nph_light_curves?'+
      'POS='+encodeURIComponent('CIRCLE '+ra+' '+dec+' 0.0008')+'&BANDNAME='+b+'&FORMAT=CSV&BAD_CATFLAGS_MASK=32768';
    const text=UrlFetchApp.fetch(url,{muteHttpExceptions:true}).getContentText();
    if(text.slice(0,3)==='<!D') throw new Error('IRSA returned an error page');
    bands[b]=parseZtf_(text);
  });
  const s={g:stats_(bands.g),r:stats_(bands.r)};
  const dips={g:episodes_(bands.g,s.g),r:episodes_(bands.r,s.r)};
  const total=dips.g.length+dips.r.length;
  const c1=(s.g.depth>=s.g.threshold)||(s.r.depth>=s.r.threshold);
  const c3=[...dips.g,...dips.r].some(x=>x.duration>1);
  const c5=total>=2&&dips.g.length>=1&&dips.r.length>=1;
  // Browser-side/Apps Script verdict intentionally provisional: no Lomb–Scargle.
  // No colour rejection is possible from non-simultaneous sparse observations.
  const status=(!c1||!c3||!c5)?'rejected':'review';
  return {status:status,criteria:{criterion_1_dip:c1,criterion_3_duration:c3,criterion_5_repeated:c5,episodes_g:dips.g.length,episodes_r:dips.r.length,median_g:s.g.median,median_r:s.r.median,sigma_g:s.g.sigma,sigma_r:s.r.sigma,threshold_g:s.g.threshold,threshold_r:s.r.threshold,depth_g:s.g.depth,depth_r:s.r.depth},summary:'Preliminary check only. C1='+c1+'; C3='+c3+'; C5='+c5+'. Color and Lomb–Scargle checks are only performed by verify.py.'};
}
function parseZtf_(text) {
  const lines=text.split(/\r?\n/).filter(x=>x.trim()&&!/^\s*#/.test(x)); if(!lines.length)return [];
  const h=Utilities.parseCsv(lines[0])[0].map(x=>x.trim().toLowerCase());
  return lines.slice(1).map(line=>{const v=Utilities.parseCsv(line)[0],o={};h.forEach((k,i)=>o[k]=v[i]);
    const t=Number(o.hmjd||o.mjd||o.jd),m=Number(o.mag||o.magpsf),f=Number(o.catflags||0);
    return {t:t,m:m,flags:Number.isFinite(f)?f:0};}).filter(x=>Number.isFinite(x.t)&&Number.isFinite(x.m)&&(x.flags & 32768)===0);
}
function stats_(rows){if(!rows.length)return {median:0,sigma:.02,threshold:.5,depth:0};
  const m=median_(rows.map(x=>x.m)),mad=median_(rows.map(x=>Math.abs(x.m-m))),sigma=Math.max(1.4826*mad,.02),threshold=Math.max(.5,4*sigma);
  const depth=Math.max(0,...rows.map(x=>x.m-m));return {median:m,sigma:sigma,threshold:threshold,depth:depth};}
function median_(a){a=a.slice().sort((x,y)=>x-y);return a.length%2?a[(a.length-1)/2]:(a[a.length/2-1]+a[a.length/2])/2;}
function episodes_(rows,s){const p=rows.filter(x=>x.m>=s.median+s.threshold).sort((a,b)=>a.t-b.t),groups=[];
  p.forEach(x=>{if(!groups.length||x.t-groups[groups.length-1].slice(-1)[0].t>1)groups.push([x]);else groups[groups.length-1].push(x);});
  return groups.filter(g=>g.length>1&&g[g.length-1].t-g[0].t>1).map(g=>({duration:g[g.length-1].t-g[0].t}));}
function notify_(to,subject,body){if(to)MailApp.sendEmail(to,subject,body);}
function commitCandidate_(r,submittedBy){
  const props=PropertiesService.getScriptProperties(),token=props.getProperty('GITHUB_TOKEN'),owner=props.getProperty('GITHUB_OWNER'),repo=props.getProperty('GITHUB_REPO'),branch=props.getProperty('GITHUB_BRANCH')||'main';
  if(!token||!owner||!repo)throw new Error('Missing GitHub script properties');
  const api='https://api.github.com/repos/'+owner+'/'+repo+'/contents/'+CSV_PATH;
  const headers={Authorization:'Bearer '+token,Accept:'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'};
  const get=UrlFetchApp.fetch(api+'?ref='+encodeURIComponent(branch),{headers:headers,muteHttpExceptions:true});
  if(get.getResponseCode()!==200)throw new Error('GitHub CSV read failed: HTTP '+get.getResponseCode());
  const obj=JSON.parse(get.getContentText()),csv=Utilities.newBlob(Utilities.base64Decode(obj.content.replace(/\n/g,''))).getDataAsString();
  const lines=csv.trim().split(/\r?\n/);let seq=1;lines.slice(1).forEach(l=>{const n=Number(l.split(',')[0]);if(Number.isFinite(n))seq=Math.max(seq,n+1);});
  const id=designation_(r.ra,r.dec),num='DSX-'+new Date().getFullYear()+'-'+('0000'+seq).slice(-4);
  const row=[seq,id,r.ra,r.dec,'','','',submittedBy,'',new Date().toISOString().slice(0,10),'review'];
  const updated=csv.trimEnd()+'\n'+row.map(csvEscape_).join(',')+'\n';
  const payload={message:'Add candidate '+num,branch:branch,sha:obj.sha,content:Utilities.base64Encode(updated,Utilities.Charset.UTF_8)};
  const put=UrlFetchApp.fetch(api,{method:'put',contentType:'application/json',headers:headers,payload:JSON.stringify(payload),muteHttpExceptions:true});
  if(put.getResponseCode()<200||put.getResponseCode()>=300)throw new Error('GitHub commit failed: HTTP '+put.getResponseCode());
}
function csvEscape_(v){v=String(v);return /[",\n]/.test(v)?'"'+v.replace(/"/g,'""')+'"':v;}
function designation_(ra,dec){const z=Math.PI/180,dd=dec,hh=ra/15;const H=Math.floor(hh),M=Math.floor((hh-H)*60),S=((hh-H)*60-M)*60;const sign=dd>=0?'+':'-',ad=Math.abs(dd),D=Math.floor(ad),m=Math.floor((ad-D)*60),s=Math.round(((ad-D)*60-m)*60);return 'DSX J'+('0'+H).slice(-2)+('0'+M).slice(-2)+S.toFixed(1).padStart(4,'0')+sign+('0'+D).slice(-2)+('0'+m).slice(-2)+('0'+s).slice(-2);}
