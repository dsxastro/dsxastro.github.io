/* DISCO / DSX — Apps Script bound to the submission response Sheet.
 * Keep TEST=true until end-to-end checks pass.
 * Script Properties: GITHUB_TOKEN, GITHUB_OWNER=dsxastro, GITHUB_REPO=dsxastro.github.io,
 * GITHUB_BRANCH=main, PROJECT_EMAIL=dsx.catalogue@gmail.com.
 */
const TEST = true;
const CSV_PATH = 'catalogue.csv';
const HEADER = ['seq','id','ra','dec','dip_depth','dip_duration','wise_excess','submitted_by','literature_discoverer','date','status'];

function onFormSubmit(e) {
  const named = (e && e.namedValues) || {};
  // Form labels may be French or English. Never infer consent from an empty answer.
  const raText = pick(named, ['RA (degrés)', 'RA (degrees)']);
  const decText = pick(named, ['Dec (degrés)', 'Dec (degrees)']);
  const firstName = pick(named, ['Prénom', 'First name', 'First Name']);
  const lastName = pick(named, ['Nom', 'Last name', 'Last Name']);
  const submittedBy = [firstName, lastName].filter(Boolean).join(' ').trim();
  const consent = hasConsent(pick(named, ['Consentement', 'Consent', 'Consentement RGPD', 'GDPR consent']));
  let respondentEmail = '';
  try {
    respondentEmail = e && e.response && e.response.getRespondentEmail
      ? String(e.response.getRespondentEmail() || '').trim() : '';
  } catch (err) {
    Logger.log('WARNING: Could not read respondent email: ' + err.message);
  }
  if (!respondentEmail) Logger.log('WARNING: Respondent email is empty; no email can be sent.');

  // Consent is a hard gate: do not run the candidate check or write to GitHub without it.
  if (!consent) {
    Logger.log('Submission not processed: consent is missing or unchecked.');
    if (respondentEmail) sendOrLog_(respondentEmail, 'DSX submission not processed',
      'Your submission was not processed because consent was not provided.');
    return;
  }
  if (!raText || !decText) {
    sendOrLog_(respondentEmail, 'DSX submission — missing coordinates',
      'RA and Dec must both be provided.');
    return;
  }
  const ra = Number(raText), dec = Number(decText);
  if (!Number.isFinite(ra) || !Number.isFinite(dec) || ra < 0 || ra >= 360 || dec < -90 || dec > 90) {
    sendOrLog_(respondentEmail, 'DSX submission — invalid coordinates',
      'Coordinates are invalid. Check RA (0 to <360 degrees) and Dec (-90 to +90 degrees).');
    return;
  }
  let result;
  try { result = quickCheck_(ra, dec); }
  catch (err) { result = {status:'review', summary:'ZTF data retrieval failed: ' + err.message}; }
  const report = {ra:ra, dec:dec, submittedBy:submittedBy, status:result.status,
    summary:result.summary, criteria:result.criteria || {}};
  const message = 'Provisional automated result: ' + report.status + '\n' + report.summary +
    '\nThis is not scientific confirmation. Run verify.py for the complete five-criterion assessment.';
  sendOrLog_(respondentEmail, 'DSX submission — provisional result', message);
  if (result.status !== 'rejected') {
    if (TEST) Logger.log(JSON.stringify({action:'would_commit_candidate', report:report}));
    else commitCandidate_(report);
  }
}

// Return the first non-empty answer among the supplied language variants.
function pick(namedValues, labels) {
  for (const label of labels) {
    const value = namedValues[label];
    if (value !== undefined && value !== null) {
      const text = Array.isArray(value) ? String(value[0] || '').trim() : String(value).trim();
      if (text) return text;
    }
  }
  return '';
}
function hasConsent(value) {
  return ['yes','oui','i agree','j\'accepte','accepted','true'].includes(String(value || '').trim().toLowerCase());
}
function sendOrLog_(to, subject, body) {
  if (!to) { Logger.log('WARNING: Email not sent; respondent email is empty. Subject: ' + subject); return; }
  if (TEST) Logger.log(JSON.stringify({action:'would_send_email',to:to,subject:subject,body:body}));
  else MailApp.sendEmail(to, subject, body);
}

function quickCheck_(ra, dec) {
  const bands = {};
  ['g','r'].forEach(function(band) {
    const url = 'https://irsa.ipac.caltech.edu/cgi-bin/ZTF/nph_light_curves?' +
      'POS=' + encodeURIComponent('CIRCLE ' + ra + ' ' + dec + ' 0.0008') +
      '&BANDNAME=' + band + '&FORMAT=CSV&BAD_CATFLAGS_MASK=32768';
    const text = UrlFetchApp.fetch(url, {muteHttpExceptions:true}).getContentText();
    if (text.slice(0,3) === '<!D') throw new Error('IRSA returned an error page');
    bands[band] = parseZtf_(text);
  });
  const stats = {g:stats_(bands.g), r:stats_(bands.r)};
  const episodes = {g:episodes_(bands.g,stats.g), r:episodes_(bands.r,stats.r)};
  const episodeCount = episodes.g.length + episodes.r.length;
  const criterion1 = stats.g.depth >= stats.g.threshold || stats.r.depth >= stats.r.threshold;
  const criterion3 = [].concat(episodes.g,episodes.r).some(function(x){return x.duration > 1;});
  const criterion5 = episodeCount >= 2 && episodes.g.length >= 1 && episodes.r.length >= 1;
  // Provisional only: Apps Script does not compute color agreement or Lomb–Scargle.
  const status = (!criterion1 || !criterion3 || !criterion5) ? 'rejected' : 'review';
  return {status:status, criteria:{criterion_1_dip:criterion1,criterion_3_duration:criterion3,
    criterion_5_repeated:criterion5,g_episodes:episodes.g.length,r_episodes:episodes.r.length,
    g_median:stats.g.median,r_median:stats.r.median,g_sigma:stats.g.sigma,r_sigma:stats.r.sigma,
    g_threshold:stats.g.threshold,r_threshold:stats.r.threshold,g_depth:stats.g.depth,r_depth:stats.r.depth},
    summary:'Preliminary check only. Criteria 1, 3, and 5 were checked; color and Lomb–Scargle require verify.py.'};
}
function parseZtf_(text) {
  const lines = text.split(/\r?\n/).filter(function(line){return line.trim() && !/^\s*#/.test(line);});
  if (!lines.length) return [];
  const header = Utilities.parseCsv(lines[0])[0].map(function(x){return x.trim().toLowerCase();});
  return lines.slice(1).map(function(line) {
    const values = Utilities.parseCsv(line)[0], row = {};
    header.forEach(function(key,index){row[key]=values[index];});
    const time = Number(row.hmjd || row.mjd || row.jd), magnitude = Number(row.mag || row.magpsf);
    const flags = Number(row.catflags || 0);
    return {time:time, magnitude:magnitude, flags:Number.isFinite(flags)?flags:0};
  }).filter(function(point){return Number.isFinite(point.time) && Number.isFinite(point.magnitude) && (point.flags & 32768) === 0;});
}
function stats_(rows) {
  if (!rows.length) return {median:0,sigma:0.02,threshold:0.5,depth:0};
  const median = median_(rows.map(function(x){return x.magnitude;}));
  const mad = median_(rows.map(function(x){return Math.abs(x.magnitude-median);}));
  const sigma = Math.max(1.4826*mad,0.02), threshold = Math.max(0.5,4*sigma);
  const depth = Math.max.apply(null,[0].concat(rows.map(function(x){return x.magnitude-median;})));
  return {median:median,sigma:sigma,threshold:threshold,depth:depth};
}
function median_(values) {
  const sorted = values.slice().sort(function(a,b){return a-b;});
  return sorted.length%2 ? sorted[(sorted.length-1)/2] : (sorted[sorted.length/2-1]+sorted[sorted.length/2])/2;
}
function episodes_(rows, bandStats) {
  const points = rows.filter(function(x){return x.magnitude>=bandStats.median+bandStats.threshold;})
    .sort(function(a,b){return a.time-b.time;});
  const groups=[];
  points.forEach(function(point){
    if (!groups.length || point.time-groups[groups.length-1].slice(-1)[0].time>1) groups.push([point]);
    else groups[groups.length-1].push(point);
  });
  return groups.filter(function(group){return group.length>1 && group[group.length-1].time-group[0].time>1;})
    .map(function(group){return {duration:group[group.length-1].time-group[0].time};});
}

// seq is the record number: DSX-YYYY-NNNN. id remains the permanent coordinate designation.
function commitCandidate_(report) {
  const properties = PropertiesService.getScriptProperties();
  const token=properties.getProperty('GITHUB_TOKEN'), owner=properties.getProperty('GITHUB_OWNER');
  const repo=properties.getProperty('GITHUB_REPO'), branch=properties.getProperty('GITHUB_BRANCH')||'main';
  if (!token || !owner || !repo) throw new Error('Missing GitHub script properties');
  const api='https://api.github.com/repos/'+owner+'/'+repo+'/contents/'+CSV_PATH;
  const headers={Authorization:'Bearer '+token,Accept:'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'};
  const get=UrlFetchApp.fetch(api+'?ref='+encodeURIComponent(branch),{headers:headers,muteHttpExceptions:true});
  if (get.getResponseCode()!==200) throw new Error('GitHub CSV read failed: HTTP '+get.getResponseCode());
  const object=JSON.parse(get.getContentText());
  const csv=Utilities.newBlob(Utilities.base64Decode(object.content.replace(/\n/g,''))).getDataAsString();
  const lines=csv.trim().split(/\r?\n/), year=new Date().getUTCFullYear();
  let sequence=1;
  lines.slice(1).forEach(function(line){
    const field=line.split(',')[0], match=field.match(/^DSX-(\d{4})-(\d{4})$/);
    if (match && Number(match[1])===year) sequence=Math.max(sequence,Number(match[2])+1);
  });
  const recordNumber='DSX-'+year+'-'+('0000'+sequence).slice(-4);
  const row=[recordNumber,designation_(report.ra,report.dec),report.ra,report.dec,'','','',report.submittedBy||'','',new Date().toISOString().slice(0,10),'review'];
  const updated=csv.trimEnd()+'\n'+row.map(csvEscape_).join(',')+'\n';
  const payload={message:'Add candidate '+recordNumber,branch:branch,sha:object.sha,
    content:Utilities.base64Encode(updated,Utilities.Charset.UTF_8)};
  const put=UrlFetchApp.fetch(api,{method:'put',contentType:'application/json',headers:headers,
    payload:JSON.stringify(payload),muteHttpExceptions:true});
  if (put.getResponseCode()<200 || put.getResponseCode()>=300) throw new Error('GitHub commit failed: HTTP '+put.getResponseCode());
}
function csvEscape_(value) {
  const text=String(value);
  return /[",\n]/.test(text) ? '"'+text.replace(/"/g,'""')+'"' : text;
}
function designation_(ra,dec) {
  const hours=ra/15, hour=Math.floor(hours), minute=Math.floor((hours-hour)*60);
  const second=(((hours-hour)*60-minute)*60).toFixed(1).padStart(4,'0');
  const sign=dec>=0?'+':'-', absolute=Math.abs(dec), degree=Math.floor(absolute);
  const arcminute=Math.floor((absolute-degree)*60), arcsecond=Math.round(((absolute-degree)*60-arcminute)*60);
  return 'DSX J'+('0'+hour).slice(-2)+('0'+minute).slice(-2)+second+sign+
    ('0'+degree).slice(-2)+('0'+arcminute).slice(-2)+('0'+arcsecond).slice(-2);
}
