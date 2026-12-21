#!/usr/bin/env python3
"""ASAS-SN Sky Patrol V3 public-data client using only Python's standard library."""
from __future__ import annotations
import json
import logging
import math
import struct
import threading
import time
import urllib.parse
import urllib.request
from urllib.error import HTTPError, URLError

ASAS_SN_TIMEOUT_SECONDS = 60
ASAS_SN_ATTEMPTS = 3
ASAS_SN_BACKOFF_SECONDS = 5
LAST_ATTEMPTS = 0

LOG = logging.getLogger(__name__)
BASE = 'https://asassn-v3.ifa.hawaii.edu'
_SEMAPHORE = threading.BoundedSemaphore(2)
_USER_AGENT = 'DISCO-DSX public-data verifier'


def _get(url):
    global LAST_ATTEMPTS
    delay = ASAS_SN_BACKOFF_SECONDS
    LAST_ATTEMPTS = 0
    for attempt in range(ASAS_SN_ATTEMPTS):
        LAST_ATTEMPTS = attempt + 1
        try:
            with _SEMAPHORE:
                req = urllib.request.Request(url, headers={'User-Agent': _USER_AGENT})
                with urllib.request.urlopen(req, timeout=ASAS_SN_TIMEOUT_SECONDS) as response:
                    return response.read()
        except (TimeoutError, URLError, HTTPError) as exc:
            retryable = (isinstance(exc, HTTPError) and 500 <= exc.code <= 599) or (isinstance(exc, URLError) and not isinstance(exc, HTTPError)) or isinstance(exc, TimeoutError)
            if not retryable or attempt + 1 >= ASAS_SN_ATTEMPTS:
                raise
            time.sleep(delay)
            delay = 15


def resolve(ra, dec):
    """Cone search; return service ID/coordinates only when within five arcsec."""
    params = urllib.parse.urlencode({'ra': float(ra), 'dec': float(dec), 'r': 60, 'limit': 100})
    data = json.loads(_get(BASE + '/v3/stars/cone?' + params).decode('utf-8'))
    matches = data if isinstance(data, list) else data.get('rows', data.get('results', data.get('stars', [])))
    if not matches:
        LOG.warning('ASAS-SN resolution failed: no cone-search match for %.8f %.8f', ra, dec)
        return None
    match = min(matches, key=lambda x: float(x.get('sep_arcsec', float('inf'))))
    sep = float(match.get('sep_arcsec', float('inf')))
    if sep > 5:
        LOG.warning('ASAS-SN resolution failed: closest result %.3f arcsec away (>5); id=%s', sep, match.get('star_id'))
        return None
    result = {'star_id': int(match['star_id']), 'ra': float(match['ra']), 'dec': float(match['dec']), 'separation_arcsec': sep, 'name': str(match.get('name', ''))}
    LOG.info('ASAS-SN resolved id=%s name=%s ra=%.8f dec=%.8f separation=%.3f arcsec', result['star_id'], result['name'], result['ra'], result['dec'], sep)
    return result


def _sp3c(buf):
    """Decode the numeric/string columns needed from the bounded SP3C format."""
    if len(buf) < 8 or buf[:4] != b'SP3C':
        raise ValueError('ASAS-SN response is not SP3C')
    hlen = struct.unpack_from('<I', buf, 4)[0]
    if hlen > 4 << 20 or 8 + hlen > len(buf):
        raise ValueError('invalid SP3C header length')
    header = json.loads(buf[8:8 + hlen].decode('utf-8'))
    n = int(header['n'])
    base = 8 + hlen
    cols = {}
    types = {'f8': ('d', 8), 'f4': ('f', 4), 'i4': ('i', 4), 'u4': ('I', 4), 'i2': ('h', 2), 'u2': ('H', 2), 'u1': ('B', 1)}
    for desc in header['columns']:
        name, typ = desc['name'], desc['type']
        start = base + desc['offset']
        size = desc['nbytes']
        raw = buf[start:start + size]
        if typ == 'str':
            offsets = struct.unpack_from('<' + 'I' * (n + 1), raw, 0)
            payload = raw[4 * (n + 1):]
            cols[name] = [payload[offsets[i]:offsets[i + 1]].decode('utf-8') for i in range(n)]
        else:
            fmt, width = types[typ]
            if desc.get('shuffled') and width > 1:
                raw = bytes(raw[j * n + i] for i in range(n) for j in range(width))
            cols[name] = list(struct.unpack('<' + fmt * n, raw))
    for name, dictionary in header.get('dictionaries', {}).items():
        if name in cols:
            cols[name] = [dictionary[int(i)] for i in cols[name]]
    curves = header.get('curves', [])
    if 'curve' in cols:
        cols['band'] = [curves[int(i)]['band'] for i in cols['curve']]
    return header, cols


def fetch_light_curve(star_id):
    """Return rows (BJD, mag, mag_err, band); report counts at each filter stage."""
    # The live service currently rejects product=reduced as an unknown parameter;
    # reduced is its default public stellar light-curve product. All other proven
    # selection parameters are sent unchanged.
    path = f'/v3/stars/{int(star_id)}/lc?aperture=default&band=all&cols=lean&rows=all&exclude_quality=0&error_model=legacy&format=sp3c'
    header, cols = _sp3c(_get(BASE + path))
    n = int(header['n'])
    LOG.info('ASAS-SN id=%s rows received=%d', star_id, n)
    out = []
    curves = header.get('curves', [])
    per_band = {b: {'rows_received': 0, 'after_detected': 0, 'after_error_cut': 0, 'returned': 0} for b in ('V', 'g')}
    for i in range(n):
        try:
            band = str(curves[int(cols['curve'][i])]['band'])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if band not in per_band:
            continue
        counts = per_band[band]
        counts['rows_received'] += 1
        try:
            detected = int(cols['detected'][i])
            err = float(cols['mag_err'][i])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if detected != 1:
            continue
        counts['after_detected'] += 1
        if not math.isfinite(err) or not 0 < err < 1.0:
            continue
        counts['after_error_cut'] += 1
        try:
            t, mag = float(cols['bjd'][i]), float(cols['mag'][i])
        except (KeyError, TypeError, ValueError, IndexError):
            continue
        if not math.isfinite(t) or not math.isfinite(mag):
            continue
        out.append((t, mag, err, band))
        counts['returned'] += 1
    LOG.info('ASAS-SN id=%s per-band filter counts: %s', star_id, per_band)
    return sorted(out, key=lambda x: x[0])
