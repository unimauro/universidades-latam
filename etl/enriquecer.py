#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Enriquecer ranking LatAm+España con 3 indicadores de calidad.

Reutiliza la lógica probada de universidades-peru/etl/actualizar.py:
  1. Núcleo investigador (OpenAlex authors)  -> inv, cit_inv, pub_inv
  2. Nature & Science (ARWU N&S, group_by)    -> ns
  3. %Q1 / %Q1-Q2 (SCImago SJR por ISSN)      -> q1_pct, q12_pct

Escribe INCREMENTAL (cada 100 unis) sobre data/universidades.json,
preservando todas las claves y agregando solo los campos nuevos.
"""
import argparse, glob, hashlib, json, math, os, subprocess, time
import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data", "universidades.json")
CACHE = os.path.join(HERE, "cache")
CACHE_OA = os.path.join(CACHE, "oa-2026-12")   # caché por corte (no reusar datos viejos)
KEY = os.environ.get("OPENALEX_API_KEY", "")   # opcional; sin correo personal en requests
MAILTO = ""
PISO_BUDGET = 60   # no agotar la cuota diaria compartida por IP
Q_CORTE = "2026-12"
OA = "https://api.openalex.org"
SJR_ANIO = 2025
SJR_PARQUET = ("https://raw.githubusercontent.com/ikashnitsky/sjrdata/master/"
               "data-raw/sjr-journal/sjr_journals-2026.parquet")
ISSN_NS = "0028-0836|0036-8075"           # Nature, Science
MIN_WORKS_Q = 400
PAISES = ["es", "br", "mx", "ar", "co", "cl", "pe", "ec", "ve", "cu",
          "bo", "py", "uy", "cr", "pa", "gt", "hn", "sv", "ni", "do", "pr"]


def log(*a):
    print(*a, flush=True)


class BudgetExhausted(Exception):
    """OpenAlex daily budget agotado (resetea a medianoche UTC)."""


def get_json(url, intentos=8):
    url = url.replace("&mailto=", "")
    if KEY:
        url += f"&api_key={KEY}"
    os.makedirs(CACHE_OA, exist_ok=True)
    ruta = os.path.join(CACHE_OA, hashlib.sha1(url.encode()).hexdigest() + ".json")
    if os.path.exists(ruta):
        with open(ruta) as f:
            return json.load(f)
    for i in range(intentos):
        try:
            r = requests.get(url, timeout=90,
                             headers={"User-Agent": "observatorio-universidades-latam/1.1"})
            if r.status_code == 200:
                rem = r.headers.get("x-ratelimit-remaining")
                if not KEY and rem is not None and int(rem) < PISO_BUDGET:
                    raise BudgetExhausted(f"quedan {rem} créditos (piso {PISO_BUDGET})")
                d = r.json()
                with open(ruta, "w") as f:
                    json.dump(d, f)
                time.sleep(0.30)
                return d
            if r.status_code == 429:
                # OpenAlex nuevo modelo de presupuesto diario: si no queda
                # budget, no tiene sentido reintentar (resetea a medianoche UTC).
                if r.headers.get("x-ratelimit-remaining") == "0" or "Insufficient budget" in r.text:
                    raise BudgetExhausted(f"retry-after={r.headers.get('retry-after')}")
                time.sleep(min(60, 10 * (i + 1))); continue
            if r.status_code in (500, 502, 503):
                time.sleep(4 * (i + 1)); continue
            raise RuntimeError(f"HTTP {r.status_code}: {url[:140]}")
        except requests.RequestException:
            if i == intentos - 1:
                raise
            time.sleep(5 * (i + 1))
    raise RuntimeError(f"agotados reintentos: {url[:140]}")


def issn8(s):
    return (s or "").replace("-", "").strip().upper()


def bare(oa):
    return oa.rsplit("/", 1)[1] if "/" in oa else oa


# ---------- SJR ----------
def cargar_sjr():
    import pandas as pd
    ruta = os.path.join(CACHE, "sjr_journals.parquet")
    if not os.path.exists(ruta):
        log("  descargando SJR parquet (~47MB)…")
        os.makedirs(CACHE, exist_ok=True)
        subprocess.run(["curl", "-sL", "--max-time", "600", "-o", ruta, SJR_PARQUET], check=True)
    df = pd.read_parquet(ruta)
    col_year = "year" if "year" in df.columns else next(c for c in df.columns if "year" in c.lower())
    df = df[df[col_year].astype(float).astype(int) == SJR_ANIO]
    col_q = next(c for c in df.columns if "quartile" in c.lower())
    col_issn = next(c for c in df.columns if c.lower() == "issn")
    m = {}
    for issn_raw, q in zip(df[col_issn], df[col_q]):
        q = str(q).strip().upper()
        if q not in ("Q1", "Q2", "Q3", "Q4"):
            continue
        for issn in str(issn_raw).replace(" ", "").split(","):
            issn = issn.strip().upper()
            if len(issn) == 8:
                if issn not in m or q < m[issn]:
                    m[issn] = q
    log(f"  SJR {SJR_ANIO}: {len(m):,} ISSN con cuartil")
    return m


# ---------- Nature & Science ----------
# NOTA: el group_by agregado por país es inservible aquí — los papers de
# Nature&Science son colaboraciones internacionales masivas, así que el tope
# de 200 grupos deja fuera universidades reales (en España excluye todo lo que
# tenga <58 papers). Se cuenta por universidad (1 llamada c/u, exacta).
def contar_ns(oa_id):
    d = get_json(f"{OA}/works?filter=institutions.id:{oa_id},"
                 f"primary_location.source.issn:{ISSN_NS}&per-page=1&mailto={MAILTO}")
    return d["meta"]["count"]


def contar_investigadores(oa_id):
    d = get_json(f"{OA}/authors?filter=last_known_institutions.id:{oa_id},"
                 f"works_count:%3E4&per-page=1&mailto={MAILTO}")
    return d["meta"]["count"]


# ---------- Q1 ----------
def fuentes_uni(oa_id):
    d = get_json(f"{OA}/works?filter=institutions.id:{oa_id}"
                 f"&group_by=primary_location.source.id&per-page=200&mailto={MAILTO}")
    out = []
    for g in d.get("group_by", []):
        k = g.get("key") or ""
        if k.startswith("https://openalex.org/S"):
            out.append((k.rsplit("/", 1)[1], g["count"]))
    return out


def resolver_issn(source_ids, cache_issn):
    faltan = [s for s in source_ids if s not in cache_issn]
    for i in range(0, len(faltan), 50):
        lote = faltan[i:i + 50]
        d = get_json(f"{OA}/sources?filter=ids.openalex:{'|'.join(lote)}"
                     f"&per-page=50&select=id,issn_l,issn&mailto={MAILTO}")
        for s in d.get("results", []):
            sid = s["id"].rsplit("/", 1)[1]
            issns = set()
            if s.get("issn_l"):
                issns.add(issn8(s["issn_l"]))
            for x in s.get("issn") or []:
                issns.add(issn8(x))
            cache_issn[sid] = [x for x in issns if len(x) == 8]
        for s in lote:
            cache_issn.setdefault(s, [])


def precargar_issn(cache_issn):
    """Reusa respuestas /sources ya cacheadas (cualquier corte): ISSN de una revista no cambia."""
    for f in glob.glob(os.path.join(CACHE, "**", "*.json"), recursive=True):
        try:
            d = json.load(open(f))
        except Exception:
            continue
        for s in (d.get("results") or []) if isinstance(d, dict) else []:
            if isinstance(s, dict) and "issn_l" in s and str(s.get("id", "")).split("/")[-1].startswith("S"):
                issns = {issn8(s["issn_l"])} if s.get("issn_l") else set()
                issns |= {issn8(x) for x in s.get("issn") or []}
                cache_issn[s["id"].rsplit("/", 1)[1]] = [x for x in issns if len(x) == 8]


def calidad_q(fuentes, cache_issn, sjr):
    denom = q1 = q12 = 0
    for sid, n in fuentes:
        issns = cache_issn.get(sid, [])
        if not issns:   # sin ISSN = repositorio/tesis/otros: fuera del denominador
            continue
        denom += n
        qs = [sjr[i] for i in issns if i in sjr]
        if not qs:
            continue
        q = min(qs)
        if q == "Q1":
            q1 += n
        if q in ("Q1", "Q2"):
            q12 += n
    if not denom:
        return None, None
    return round(100 * q1 / denom, 1), round(100 * q12 / denom, 1)


def recalcular_q_julio(unis, cache_issn, sjr):
    """Recalcula %Q1 del corte jul-2026 con el denominador nuevo (solo revistas con ISSN),
    usando las respuestas group_by cacheadas en jul-2026 (sin llamar a la API)."""
    n = 0
    for u in unis:
        if u.get("q_corte") != "2026-07" or "q1_pct" not in u:
            continue
        url = (f"{OA}/works?filter=institutions.id:{bare(u['oa'])}"
               f"&group_by=primary_location.source.id&per-page=200&mailto=unimauro@gmail.com")
        ruta = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest() + ".json")
        if not os.path.exists(ruta):
            u.pop("q1_pct", None); u.pop("q12_pct", None); continue
        d = json.load(open(ruta))
        fs = [(g["key"].rsplit("/", 1)[1], g["count"]) for g in d.get("group_by", [])
              if (g.get("key") or "").startswith("https://openalex.org/S")]
        q1, q12 = calidad_q(fs, cache_issn, sjr)
        if q1 is None:
            u.pop("q1_pct", None); u.pop("q12_pct", None)
        else:
            u["q1_pct"], u["q12_pct"] = q1, q12; n += 1
    log(f"  %Q1 jul-2026 recalculado (denominador solo revistas): {n}")


def guardar(base):
    tmp = DATA + ".tmp"
    with open(tmp, "w") as f:
        json.dump(base, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, DATA)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--paises", default="", help="ej. PE,CL (vacío = todos)")
    ap.add_argument("--top", type=int, default=0, help="solo las N de mayor índice por filtro")
    ap.add_argument("--refrescar", action="store_true", help="recalcular aunque ya tenga datos")
    ap.add_argument("--recalcular-julio", action="store_true", help="%%Q1 jul-2026 con denominador nuevo (offline)")
    args = ap.parse_args()
    with open(DATA) as f:
        base = json.load(f)
    unis = base["unis"]
    log(f"Universidades: {len(unis)}")

    log("1) SJR parquet…")
    sjr = cargar_sjr()

    log("2) OpenAlex por universidad (inv + N&S + Q1)…")
    cache_issn = {}
    precargar_issn(cache_issn)
    log(f"  ISSN precargados desde caché: {len(cache_issn):,}")
    if args.recalcular_julio:
        recalcular_q_julio(unis, cache_issn, sjr)
    paises = {p.strip().upper() for p in args.paises.split(",") if p.strip()}
    orden = sorted([u for u in unis if u.get("tipo", "universidad") == "universidad"
                    and (not paises or u["cc"] in paises)], key=lambda x: -x.get("score", 0))
    if args.top:
        orden = orden[:args.top]
    if args.refrescar:
        for u in orden:
            if True:
                for k in ("ns", "inv", "pub_inv", "cit_inv", "q1_pct", "q12_pct", "q_corte"):
                    u.pop(k, None)
    n = len(orden)
    hecho = 0
    detenido = False
    for i, u in enumerate(orden, 1):
        oa_id = bare(u["oa"])
        # resume: ya completo (inv presente y, si aplica, q1_pct) -> saltar
        completo = ("inv" in u) and (u["works"] < MIN_WORKS_Q or "q1_pct" in u or u.get("inv") == 0)
        if completo and "ns" in u:
            continue
        try:
            if "ns" not in u:
                u["ns"] = contar_ns(oa_id)
            if "inv" not in u:
                u["inv"] = contar_investigadores(oa_id)
            if u["inv"]:
                u["pub_inv"] = round(u["works"] / u["inv"], 1)
                u["cit_inv"] = round(u["cited"] / u["inv"], 1)
            else:
                u["pub_inv"] = u["cit_inv"] = None
            if u["works"] >= MIN_WORKS_Q and "q1_pct" not in u:
                fs = fuentes_uni(oa_id)
                resolver_issn([s for s, _ in fs], cache_issn)
                q1, q12 = calidad_q(fs, cache_issn, sjr)
                if q1 is not None:
                    u["q1_pct"], u["q12_pct"] = q1, q12
            u["q_corte"] = Q_CORTE
            hecho += 1
        except BudgetExhausted as e:
            log(f"  BUDGET agotado en {u['name'][:40]} ({e}). Guardo y salgo; "
                f"re-ejecutar tras reset (medianoche UTC) para continuar por caché.")
            guardar(base)
            detenido = True
            break
        except Exception as e:
            log(f"  !! {u['name'][:40]}: {e}")
        if hecho and hecho % 50 == 0:
            guardar(base)
            log(f"  ~{i}/{n} (nuevos={hecho}) guardado ({u['name'][:35]})")

    guardar(base)
    # resumen
    ci = sum(1 for u in unis if u.get("inv"))
    cq = sum(1 for u in unis if u.get("q1_pct") is not None)
    cn = sum(1 for u in unis if u.get("ns", 0) > 0)
    cns = sum(1 for u in unis if "ns" in u)
    log(f"{'PARCIAL (budget)' if detenido else 'LISTO ✓'}  inv>0={ci}  ns_calc={cns}  "
        f"q1_pct={cq}  ns>0={cn}  ns_total={sum(u.get('ns',0) for u in unis)}")


if __name__ == "__main__":
    main()
