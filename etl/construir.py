#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Construye data/universidades.json (lo que lee el dashboard).

Entradas (todas en data/):
  universidades-latam-raw.json  <- etl/pull_base.py   (entidades OpenAlex)
  auditoria-openalex.json       <- etl/auditar.py     (works_core + lineage)
  nombres-es.json               (nombre oficial en español si OpenAlex lo da en inglés)
  clasificacion.json            (manual: centros/colisiones excluidos, con motivo)
  universidades.json previo     (se conservan indicadores de calidad ya calculados
                                 de unis no re-enriquecidas, con su fecha de corte)

Índice (igual que v1, salvo volumen = trabajos /works sin xpac):
  score = 100 * (0.45*h/max_h + 0.25*min(cpp,p95)/p95
                 + 0.15*log10(works)/log10(max_works) + 0.15*log10(cited)/log10(max_cited))
  cpp = citas / works_core. Normalización sobre las universidades incluidas.

Exclusiones (tipo != 'universidad', no reciben puesto):
  - 'subunidad': su padre (lineage OpenAlex) ya está en el ranking -> doble conteo.
  - 'centro' / 'colision' / 'duplicado': según data/clasificacion.json.
"""
import json, math, os, sys
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data")
CORTE = sys.argv[1] if len(sys.argv) > 1 else date.today().isoformat()
CAMPOS_Q = ("ns", "inv", "pub_inv", "cit_inv", "q1_pct", "q12_pct", "q_corte")


def load(n):
    with open(os.path.join(DATA, n), encoding="utf-8") as f:
        return json.load(f)


raw = load("universidades-latam-raw.json")
aud = load("auditoria-openalex.json")
clas = load("clasificacion.json")
prev = {u["oa"]: u for u in load("universidades.json")["unis"]}
nombres = load("nombres-es.json")
core, lineage = aud["works_core"], aud["lineage"]
ids = {u["oa"] for u in raw}

unis = []
for r in raw:
    u = dict(r)
    if r["oa"] in nombres:
        u["name_oa"], u["name"] = r["name"], nombres[r["oa"]]
    u["works_oa"] = r["works"]                  # entidad OpenAlex (incluye xpac/repositorios)
    u["works"] = core.get(r["oa"], r["works"])  # /works por defecto (reproducible)
    u["cpp"] = round(u["cited"] / u["works"], 1) if u["works"] else 0
    u["wr"] = sum(y["w"] for y in r["by"] if 2021 <= y["y"] <= 2025)
    u["region"] = "España" if r["cc"] == "ES" else "Latinoamérica"
    padres = [p for p in lineage.get(r["oa"], []) if p != r["oa"] and p in ids]
    if r["oa"] in clas:
        u["tipo"] = clas[r["oa"]]["tipo"]
        u["motivo"] = clas[r["oa"]]["motivo"]
    elif padres:
        u["tipo"] = "subunidad"
        u["motivo"] = "sub-unidad de " + next(x["name"] for x in raw if x["oa"] == padres[0]) + " (doble conteo)"
    else:
        u["tipo"] = "universidad"
    ratio = u["works_oa"] / u["works"] if u["works"] else 1
    if ratio >= 1.5:
        u["flag"] = "repositorio"   # >=50 % del conteo de la entidad son registros xpac
    p = prev.get(r["oa"])
    if p:  # conservar indicadores de calidad ya calculados (con su fecha de corte)
        for k in CAMPOS_Q:
            if k in p:
                u[k] = p[k]
        if "q1_pct" in p or "inv" in p:
            u.setdefault("q_corte", "2026-07")
    unis.append(u)

U = [u for u in unis if u["tipo"] == "universidad"]
mh = max(u["h"] for u in U)
mw = math.log10(max(u["works"] for u in U))
mc = math.log10(max(u["cited"] for u in U))
cpps = sorted(u["cpp"] for u in U)
p95 = cpps[min(len(cpps) - 1, math.ceil(0.95 * len(cpps)) - 1)]
for u in U:
    u["score"] = round(100 * (0.45 * u["h"] / mh + 0.25 * min(u["cpp"], p95) / p95
                              + 0.15 * math.log10(max(u["works"], 1)) / mw
                              + 0.15 * math.log10(max(u["cited"], 1)) / mc), 1)
U.sort(key=lambda u: (-u["score"], -u["h"]))
for i, u in enumerate(U, 1):
    u["rank"] = i
excl = [u for u in unis if u["tipo"] != "universidad"]
for u in excl:
    u.pop("rank", None); u.pop("score", None)

n_q = sum(1 for u in U if u.get("q1_pct") is not None)
meta = {
    "fuente": "OpenAlex (CC0) + SCImago SJR 2025",
    "extraido": CORTE,
    "corte_openalex": CORTE,
    "sjr": 2025,
    "n": len(U),
    "paises": len({u["cc"] for u in U}),
    "indice": "score=100*(0.45*nh+0.25*ncpp+0.15*nw+0.15*ncited); works = /works sin xpac",
    "p95_cpp": p95,
    "enriquecidos": n_q,
    "q1pend": len(U) - n_q,
    "centros_excluidos": sum(1 for u in excl if u["tipo"] == "centro"),
    "subunidades_excluidas": sum(1 for u in excl if u["tipo"] == "subunidad"),
    "colisiones": sum(1 for u in excl if u["tipo"] == "colision"),
    "duplicados": sum(1 for u in excl if u["tipo"] == "duplicado"),
    "flag_repositorio": sum(1 for u in U if u.get("flag") == "repositorio"),
    "nota": "Ranking bibliométrico exploratorio, no oficial. Reproducible con la API pública de OpenAlex.",
}
out = {"meta": meta, "unis": U + excl}
with open(os.path.join(DATA, "universidades.json"), "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
print(json.dumps(meta, ensure_ascii=False, indent=1))
