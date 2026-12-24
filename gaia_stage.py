#!/usr/bin/env python3
"""DSX · étage Gaia DR3 — mesure AVANT ZTF.

Rôle dans la cascade :
    1. Gaia d'abord  (rapide, tout le ciel, brillant jusqu'à G~3, sans token)
    2. ZTF ensuite   (10 critères, badge Verified)
    3. Si ZTF échoue et Gaia est bon -> le candidat part en revue humaine
       avec le badge « gaia-only ». Il n'est JAMAIS rejeté pour cause de couverture.

Pourquoi Gaia ne remplace pas ZTF : gaiadr3.vari_summary ne donne que min/max par
bande (pas d'époques dans le TAP DR3), donc Gaia ne sait pas mesurer la durée d'un
dip, le nombre d'événements, ni la FAP de périodicité. Il note 7 critères sur 10.

Critères Gaia (7) :
    G1 profondeur   range_mag_g_fov        >= 0.50 mag
    G2 points       num_selected_g_fov     >= 20
    G3 base         time_duration_g_fov    >= 500 j
    G4 vu en BP     range_mag_bp           >= 0.25 mag
    G5 vu en RP     range_mag_rp           >= 0.25 mag
    G6 astrométrie  ruwe                   <  3.0        (1,4 rejetait les étoiles jeunes)

Le test achromatique N'EST PAS dans Gaia : range_bp et range_rp sont des
minima/maxima pris à des transits différents, jamais simultanés. Il reste ZTF-only.

Aucune exception ne sort de measure() : en cas de panne Gaia, on renvoie
gaia_status='unavailable' et la cascade continue vers ZTF.
"""
from __future__ import annotations

import csv
import io
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

GAIA_TAP = "https://gea.esac.esa.int/tap-server/tap/sync"
RADIUS_DEG = 0.0005                    # 1,8 arcsec
HTTP_TIMEOUT = 60
RETRIES = 3
RETRY_PAUSE = 6.0
CACHE_PATH = os.environ.get("GAIA_CACHE_PATH", "gaia_cache.json")

# Le cache est versionné : sans cela, une mesure calculée avec d'anciens critères
# resservirait après un changement de seuils (bug attrapé le 24/12).
CACHE_VERSION = "v2.2-6crit"

# Garde-fous de production : Gaia est un étage, pas une source de panne.
ENABLED = os.environ.get("GAIA_ENABLED", "1") not in ("0", "false", "False", "")
MAX_QUERIES = int(os.environ.get("GAIA_MAX_QUERIES", "200") or 200)
_used = 0

THRESHOLDS = {
    "depth": 0.50,      # G1
    "gray": 0.15,       # informatif seulement (plus un critère)
    "points": 20,       # G3
    "baseline": 500.0,  # G4
    "band_amp": 0.25,   # G5 / G6
    "ruwe": 3.0,        # G6 — 1,4 rejetait UX Ori (1,64) : les étoiles jeunes ont un disque/compagnon
}

# 6 critères seulement. Le test achromatique a été RETIRÉ : range_mag_bp et
# range_mag_rp sont des minima/maxima sur 34 mois, pris à des transits différents —
# ils ne sont pas simultanés, donc |dBP-dRP| ne mesure pas la couleur d'un même dip.
# Vérifié sur MV Lyr (0,922), UX Ori (0,602), WW Vul (0,546) : les trois vrais
# candidats à poussière échouaient. Le test achromatique reste ZTF-only (critère 6).
CRITERIA = [
    {"id": "G1", "name": "Gaia dip depth >= 0.50 mag"},
    {"id": "G2", "name": "At least 20 Gaia transits"},
    {"id": "G3", "name": "Baseline >= 500 days"},
    {"id": "G4", "name": "Dip seen in BP (>= 0.25 mag)"},
    {"id": "G5", "name": "Dip seen in RP (>= 0.25 mag)"},
    {"id": "G6", "name": "Astrometry usable (ruwe < 3.0)"},
]

_ADCQL = """
SELECT TOP 1 g.source_id, g.ra, g.dec, g.phot_g_mean_mag, g.ruwe,
       v.num_selected_g_fov, v.range_mag_g_fov, v.range_mag_bp, v.range_mag_rp,
       v.median_mag_g_fov, v.time_duration_g_fov
FROM gaiadr3.gaia_source AS g
LEFT OUTER JOIN gaiadr3.vari_summary AS v ON g.source_id = v.source_id
WHERE CONTAINS(POINT('ICRS', g.ra, g.dec),
               CIRCLE('ICRS', %.6f, %.6f, %.7f)) = 1
"""


# --------------------------------------------------------------------------- #
# accès réseau
# --------------------------------------------------------------------------- #
def _query(adql: str) -> list[dict]:
    """Une requête ADQL synchrone. Lève en cas d'échec (géré par l'appelant)."""
    data = urllib.parse.urlencode({
        "REQUEST": "doQuery", "LANG": "ADQL", "FORMAT": "csv", "QUERY": adql,
    }).encode()
    req = urllib.request.Request(GAIA_TAP, data=data,
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as r:
        txt = r.read().decode("utf-8", "replace")
    if txt.lstrip().startswith("<"):
        # VOTable = le serveur a renvoyé une erreur (503 surchargé, ADQL invalide…)
        raise RuntimeError("gaia_tap_error")
    return list(csv.DictReader(io.StringIO(txt)))


def _query_with_retry(adql: str) -> list[dict]:
    last = None
    for attempt in range(RETRIES):
        try:
            return _query(adql)
        except Exception as exc:                       # noqa: BLE001
            last = exc
            if attempt < RETRIES - 1:
                time.sleep(RETRY_PAUSE * (attempt + 1))
    raise RuntimeError(f"gaia_unreachable: {last}")


# --------------------------------------------------------------------------- #
# cache disque (500 objets = 500 requêtes : inutile de les refaire)
# --------------------------------------------------------------------------- #
def _cache_key(ra: float, dec: float) -> str:
    return f"{CACHE_VERSION}:{float(ra):.5f},{float(dec):.5f}"


def _cache_load() -> dict:
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:                                  # noqa: BLE001
        return {}


def _cache_save(cache: dict) -> None:
    try:
        tmp = CACHE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cache, f)
        os.replace(tmp, CACHE_PATH)
    except Exception:                                  # noqa: BLE001
        pass


# --------------------------------------------------------------------------- #
# mesure
# --------------------------------------------------------------------------- #
def _num(value):
    try:
        if value is None or value == "":
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _empty(status: str, reason: str, **extra) -> dict:
    out = {
        "gaia_status": status,
        "gaia_reason": reason,
        "gaia_ok": False,
        "gaia_source_id": "",
        "gaia_g": None,
        "gaia_ruwe": None,
        "gaia_n_points": None,
        "gaia_range_g": None,
        "gaia_range_bp": None,
        "gaia_range_rp": None,
        "gaia_gray": None,
        "gaia_baseline_days": None,
        "gaia_median_g": None,
        "gaia_criteria": [],
        "gaia_score": 0,
        "gaia_max_score": len(CRITERIA),
    }
    out.update(extra)
    return out


def measure(ra, dec, gaia_source_id="", use_cache=True) -> dict:
    """Mesure Gaia d'un candidat. Ne lève jamais. Retourne toujours un dict."""
    ra_n, dec_n = _num(ra), _num(dec)
    if ra_n is None or dec_n is None or not (0 <= ra_n <= 360) or not (-90 <= dec_n <= 90):
        return _empty("unavailable", "position invalide")

    key = _cache_key(ra_n, dec_n)
    global _used
    cache = _cache_load() if use_cache else {}
    if use_cache and key in cache:
        cached = dict(cache[key])
        # garde-fou supplémentaire : une entrée dont la note max ne correspond plus
        # au jeu de critères courant est ignorée, pas servie.
        if cached.get("gaia_max_score") == len(CRITERIA):
            cached["gaia_cached"] = True
            return cached

    if not ENABLED:
        return _empty("skipped", "étage Gaia désactivé (GAIA_ENABLED=0)")
    if _used >= MAX_QUERIES:
        return _empty("skipped", f"quota Gaia atteint pour ce run ({MAX_QUERIES})")
    _used += 1

    try:
        rows = _query_with_retry(_ADCQL % (ra_n, dec_n, RADIUS_DEG))
    except Exception as exc:                           # noqa: BLE001
        return _empty("unavailable", f"Gaia injoignable : {exc}")

    if not rows:
        result = _empty("not_found", "aucune étoile Gaia à moins de 1,8\"")
    else:
        r = rows[0]
        g = _num(r.get("phot_g_mean_mag"))
        ruwe = _num(r.get("ruwe"))
        npts = _num(r.get("num_selected_g_fov"))
        rg = _num(r.get("range_mag_g_fov"))
        rbp = _num(r.get("range_mag_bp"))
        rrp = _num(r.get("range_mag_rp"))
        base = _num(r.get("time_duration_g_fov"))
        medg = _num(r.get("median_mag_g_fov"))
        gray = abs(rbp - rrp) if (rbp is not None and rrp is not None) else None

        base_info = dict(
            gaia_source_id=str(r.get("source_id") or gaia_source_id or ""),
            gaia_g=g, gaia_ruwe=ruwe, gaia_n_points=npts,
            gaia_range_g=rg, gaia_range_bp=rbp, gaia_range_rp=rrp,
            gaia_gray=gray, gaia_baseline_days=base, gaia_median_g=medg,
        )

        if rg is None or npts is None:
            result = _empty("no_variability",
                            "étoile Gaia trouvée mais aucune variabilité publiée (DR3)",
                            **base_info)
        else:
            checks = [
                rg is not None and rg >= THRESHOLDS["depth"],
                npts is not None and npts >= THRESHOLDS["points"],
                base is not None and base >= THRESHOLDS["baseline"],
                rbp is not None and rbp >= THRESHOLDS["band_amp"],
                rrp is not None and rrp >= THRESHOLDS["band_amp"],
                ruwe is not None and ruwe < THRESHOLDS["ruwe"],
            ]
            score = sum(1 for ok in checks if ok)
            entries = [
                {"id": spec["id"], "name": spec["name"], "pass": bool(ok)}
                for spec, ok in zip(CRITERIA, checks)
            ]
            ok_all = all(checks)
            result = _empty(
                "ok",
                "dip confirmé par Gaia (6 critères, sans test de couleur)" if ok_all else
                "Gaia ne confirme pas : " + ", ".join(e["id"] for e in entries if not e["pass"]),
                **base_info,
            )
            result.update({"gaia_criteria": entries, "gaia_score": score, "gaia_ok": ok_all})

    if use_cache:
        cache[key] = result
        _cache_save(cache)
    return result


# --------------------------------------------------------------------------- #
# cascade & badge
# --------------------------------------------------------------------------- #
def badge(gaia: dict, ztf_score, ztf_veto_pass, ztf_failed: bool) -> str:
    """Un seul badge, jamais deux. ZTF tranche ; Gaia départage ; rien n'est rejeté."""
    gaia_ok = bool(gaia.get("gaia_ok"))
    ztf_ok = (not ztf_failed) and bool(ztf_veto_pass) and (ztf_score or 0) >= 7
    if ztf_failed:
        return "gaia-only" if gaia_ok else "unmeasured"
    if ztf_ok and gaia_ok:
        return "verified"
    if ztf_ok and gaia.get("gaia_status") == "ok" and not gaia_ok:
        return "contested"          # ZTF dit oui, Gaia dit non : l'humain tranche
    if (not ztf_ok) and gaia_ok:
        return "contested"          # Gaia dit oui, ZTF insuffisant : l'humain tranche
    if not ztf_ok:
        return "measured"           # ZTF a mesuré, score sous le seuil
    return "verified"


def merge_fields(gaia: dict) -> dict:
    """Champs à injecter dans measured_values (contrat additif : rien n'est écrasé)."""
    out = {k: v for k, v in gaia.items() if k.startswith("gaia_")}
    out["gaia_criteria"] = gaia.get("gaia_criteria") or []
    return out


def resolve_status(gaia: dict, ztf_failed: bool, default_status: str) -> str:
    """Gaia d'abord : si ZTF n'a rien mesuré mais que Gaia confirme, on va en revue
    (au lieu de boucler en retry) — le candidat n'est jamais perdu."""
    if ztf_failed and bool(gaia.get("gaia_ok")):
        return "review"
    return default_status


# --------------------------------------------------------------------------- #
# balayage de masse (collab 3) — conservé ici pour un seul point d'entrée
# --------------------------------------------------------------------------- #
def sweep(limit=300, depth=0.50, gray=None, points=20, gmin=8.0, gmax=16.0,
          baseline=500.0, out_path="gaia_candidates.csv") -> dict:
    """Trouve des candidats partout dans le ciel (aucun token, G 8-16).

    gray=None par défaut : le filtre de couleur a été retiré des critères (v2.2),
    il rejetait MV Lyr (0,92) et UX Ori (0,60). Ne le réactive que pour un test.
    """
    color = f"AND ABS(range_mag_bp - range_mag_rp) <= {gray} " if gray is not None else ""
    adql = (
        f"SELECT TOP {int(limit)} source_id, num_selected_g_fov, range_mag_g_fov, "
        "range_mag_bp, range_mag_rp, median_mag_g_fov, time_duration_g_fov "
        "FROM gaiadr3.vari_summary "
        f"WHERE num_selected_g_fov >= {int(points)} "
        f"AND range_mag_g_fov >= {depth} AND range_mag_g_fov <= 5.0 "
        "AND range_mag_bp >= 0.25 AND range_mag_rp >= 0.25 "
        f"{color}"
        f"AND median_mag_g_fov BETWEEN {gmin} AND {gmax} "
        f"AND time_duration_g_fov >= {baseline}"
    )
    rows = _query_with_retry(adql)
    if not rows:
        raise RuntimeError("aucune source Gaia avec ces seuils")
    ids = [r["source_id"] for r in rows]
    pos = {}
    for i in range(0, len(ids), 200):
        lst = ",".join(ids[i:i + 200])
        for c in _query_with_retry(
                "SELECT source_id, ra, dec, phot_g_mean_mag, ruwe FROM gaiadr3.gaia_source "
                f"WHERE source_id IN ({lst})"):
            pos[c["source_id"]] = c

    champs = ["name", "ra", "dec", "class_dsx", "tier", "source", "discoverer",
              "amplitude", "n_points", "gray", "median_g", "baseline_days", "ruwe", "notes"]
    n = 0
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=champs)
        w.writeheader()
        for r in sorted(rows, key=lambda x: -float(x["range_mag_g_fov"])):
            c = pos.get(r["source_id"])
            if not c:
                continue
            rg, rbp, rrp = _num(r["range_mag_g_fov"]), _num(r["range_mag_bp"]), _num(r["range_mag_rp"])
            med, base = _num(r["median_mag_g_fov"]), _num(r["time_duration_g_fov"])
            if None in (rg, rbp, rrp, med, base):
                continue
            w.writerow({
                "name": "Gaia DR3 " + r["source_id"],
                "ra": f"{float(c['ra']):.5f}", "dec": f"{float(c['dec']):.5f}",
                "class_dsx": "unclassified", "tier": 2, "source": "Gaia DR3",
                "discoverer": "Gaia DR3 (ESA/DPAC)",
                "amplitude": f"{rg:.2f}", "n_points": r["num_selected_g_fov"],
                "gray": f"{abs(rbp - rrp):.3f}", "median_g": f"{med:.2f}",
                "baseline_days": f"{base:.0f}", "ruwe": c.get("ruwe", ""),
                "notes": "non periodique, dip gris (BP/RP)",
            })
            n += 1
    return {"fichier": out_path, "candidats": n}
