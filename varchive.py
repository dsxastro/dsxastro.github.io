#!/usr/bin/env python3
"""Standard-library client for the VArchive search and ASAS-SN light curves."""
import csv
import io
import json
import logging
import math
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

VARCHIVE_TIMEOUT_SECONDS = 30
VARCHIVE_ATTEMPTS = 3
VARCHIVE_BACKOFF_SECONDS = 2
VARCHIVE_MAX_SEPARATION_ARCSEC = 5.0
VARCHIVE_MIN_EPOCHS = 10
BASE_URL = 'https://api.varchive.app'
LOG = logging.getLogger(__name__)
LAST_ATTEMPTS = 0
LAST_ERROR = ''
_LAST_LOCK = threading.Lock()
_THREAD_STATE = threading.local()


def last_attempts():
    return getattr(_THREAD_STATE, 'attempts', LAST_ATTEMPTS)


def last_error():
    return getattr(_THREAD_STATE, 'error', LAST_ERROR)


def _set_last(attempts=None, error=None):
    global LAST_ATTEMPTS, LAST_ERROR
    with _LAST_LOCK:
        if attempts is not None:
            LAST_ATTEMPTS = attempts
            _THREAD_STATE.attempts = attempts
        if error is not None:
            LAST_ERROR = error
            _THREAD_STATE.error = error


def _retry_after_seconds(value):
    if not value:
        return VARCHIVE_BACKOFF_SECONDS
    try:
        return max(0.0, float(value.strip()))
    except (TypeError, ValueError):
        try:
            parsed = time.strptime(value.strip(), '%a, %d %b %Y %H:%M:%S GMT')
            return max(0.0, time.mktime(parsed) - time.time())
        except (TypeError, ValueError, OverflowError):
            return VARCHIVE_BACKOFF_SECONDS


def _get(url):
    """GET bytes with bounded retries; HTTP 429 honors Retry-After."""
    global LAST_ATTEMPTS
    delay = VARCHIVE_BACKOFF_SECONDS
    _set_last(attempts=0, error='')
    for attempt in range(VARCHIVE_ATTEMPTS):
        _set_last(attempts=attempt + 1)
        failure = None
        try:
            request = urllib.request.Request(url, headers={'User-Agent': 'DISCO-DSX VArchive public-data client'})
            with urllib.request.urlopen(request, timeout=VARCHIVE_TIMEOUT_SECONDS) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            failure = exc
            if exc.code == 429:
                wait = _retry_after_seconds(exc.headers.get('Retry-After'))
            elif 500 <= exc.code <= 599:
                wait = delay
            else:
                raise exc
        except (TimeoutError, urllib.error.URLError) as exc:
            failure = exc
            wait = delay
        if attempt + 1 >= VARCHIVE_ATTEMPTS:
            raise failure
        time.sleep(wait)
        delay = VARCHIVE_BACKOFF_SECONDS
    raise RuntimeError('VArchive retry loop exhausted')


def _as_bool(value):
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, (int, float)):
        return value == 1
    return str(value).strip().lower() in ('true', '1')


def _epoch_count(value):
    try:
        count = int(float(value))
        return max(0, count)
    except (TypeError, ValueError, OverflowError):
        return 0


def _separation_arcsec(ra1, dec1, ra2, dec2):
    radians = math.pi / 180.0
    a1, d1, a2, d2 = ra1 * radians, dec1 * radians, ra2 * radians, dec2 * radians
    cosine = math.sin(d1) * math.sin(d2) + math.cos(d1) * math.cos(d2) * math.cos(a1 - a2)
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine)))) * 3600.0


def resolve(ra, dec):
    """Return the best VArchive match within five arcseconds, or None."""
    _set_last(attempts=0, error='')
    try:
        params = urllib.parse.urlencode({'ra': float(ra), 'dec': float(dec), 'radius_arcsec': 60})
        payload = _get(BASE_URL + '/search?' + params)
        data = json.loads(payload.decode('utf-8'))
        results = data.get('results', []) if isinstance(data, dict) else []
        candidates = []
        for row in results:
            try:
                cra, cdec = float(row['ra']), float(row['dec'])
                sep = _separation_arcsec(float(ra), float(dec), cra, cdec)
                if sep <= VARCHIVE_MAX_SEPARATION_ARCSEC:
                    key = row.get('varchive_id') or row.get('name')
                    if key:
                        has_curve = _as_bool(row.get('has_lightcurve_asassn'))
                        candidates.append((not has_curve, sep, row, key, cra, cdec))
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
        if not candidates:
            _set_last(error='')
            return None
        _, sep, row, key, cra, cdec = min(candidates, key=lambda item: (item[0], item[1]))
        result = {
            'key': str(key),
            'name': str(row.get('name') or key),
            'ra': cra,
            'dec': cdec,
            'separation_arcsec': sep,
            'asassn_epochs': _epoch_count(row.get('asassn_n_epochs')),
            'has_lightcurve_asassn': _as_bool(row.get('has_lightcurve_asassn')),
        }
        LOG.info('VArchive selected name=%s separation_arcsec=%.3f has_lightcurve_asassn=%s', result['name'], sep, result['has_lightcurve_asassn'])
        return result
    except Exception as exc:
        _set_last(error=f'{type(exc).__name__}: {exc}')
        LOG.warning('VArchive search unavailable: %s', last_error())
        return None


def _detected(value):
    if isinstance(value, bool):
        return value
    text = str(value or '').strip().lower()
    return text in ('true', '1')


def fetch_light_curve(key):
    """Fetch, filter, and sort ASAS-SN rows; network/parse failures return []."""
    _set_last(attempts=0, error='')
    counts = {band: {'rows_received': 0, 'after_detected': 0, 'after_error_cut': 0, 'returned': 0} for band in ('V', 'g')}
    out = []
    try:
        safe_key = urllib.parse.quote(str(key), safe='')
        url = BASE_URL + '/star/' + safe_key + '/lightcurve.csv?survey=asassn'
        payload = _get(url)
        text = payload.decode('utf-8-sig', 'replace')
        lines = [line for line in text.splitlines() if line.strip() and not line.lstrip().startswith('#')]
        if not lines:
            for band, stage in counts.items():
                LOG.info('VArchive %s rows_received=%d after_detected=%d after_error_cut=%d returned=%d', band, stage['rows_received'], stage['after_detected'], stage['after_error_cut'], stage['returned'])
            return out
        reader = csv.DictReader(io.StringIO('\n'.join(lines)))
        for raw_row in reader:
            if not raw_row:
                continue
            row = {(str(name).strip().lower() if name is not None else ''): value for name, value in raw_row.items() if name is not None}
            band = str(row.get('band', '')).strip()
            if band not in counts:
                continue
            stage = counts[band]
            stage['rows_received'] += 1
            try:
                detected = _detected(row.get('detected'))
                error = float(row.get('mag_err', ''))
            except (TypeError, ValueError, OverflowError):
                continue
            if not detected:
                continue
            stage['after_detected'] += 1
            if not math.isfinite(error) or not 0.0 < error < 1.0:
                continue
            stage['after_error_cut'] += 1
            try:
                epoch = float(row.get('bjd_tdb', ''))
                magnitude = float(row.get('mag', ''))
            except (TypeError, ValueError, OverflowError):
                continue
            if not math.isfinite(epoch) or not math.isfinite(magnitude):
                continue
            out.append((epoch, magnitude, error, band))
            stage['returned'] += 1
        for band, stage in counts.items():
            LOG.info('VArchive %s rows_received=%d after_detected=%d after_error_cut=%d returned=%d', band, stage['rows_received'], stage['after_detected'], stage['after_error_cut'], stage['returned'])
        return sorted(out, key=lambda item: item[0])
    except Exception as exc:
        _set_last(error=f'{type(exc).__name__}: {exc}')
        LOG.warning('VArchive light-curve retrieval unavailable for key=%s: %s', key, last_error())
        return []
