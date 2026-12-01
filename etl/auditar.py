#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Datos de auditoría OpenAlex (dic-2026) -> data/auditoria-openalex.json

1. works_core: n.º de trabajos que devuelve /works?filter=institutions.id:X
   (consulta por defecto, SIN la "expansion pack" xpac de OpenAlex). Desde 2026
   el works_count de la entidad /institutions incluye xpac (registros de
   repositorios: tesis, datasets...), que infla el volumen de universidades con
   repositorios grandes (p. ej. César Vallejo: 88.304 entidad vs 34.884 /works).
   Se obtiene barato con group_by=authorships.institutions.id (por país y luego
   en lotes de 40 ids para las que no entran en el top-200 del país).
2. lineage: jerarquía padre-hijo para excluir sub-unidades (facultades,
   institutos, campus) cuyo padre ya está en el ranking (doble conteo).

Sin correo personal en requests. API key opcional: env OPENALEX_API_KEY.
"""
import json, os, time, urllib.request
HERE = os.path.dirname(os.path.abspath(__file__)); DATA = os.path.join(HERE, "..", "data")
KEY = os.environ.get("OPENALEX_API_KEY", ""); K = f"&api_key={KEY}" if KEY else ""
H = {"User-Agent": "observatorio-universidades-latam/1.1"}
P = "es|br|mx|ar|co|cl|pe|ec|ve|cu|bo|py|uy|cr|pa|gt|hn|sv|ni|do|pr"

def get(u):
    for i in range(4):
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(u + K, headers=H), timeout=90).read())
        except Exception as e:
            print("  retry", i, repr(e)[:80]); time.sleep(5 * (i + 1))
    raise SystemExit("fallo de descarga")

raw = json.load(open(os.path.join(DATA, "universidades-latam-raw.json")))
ours = {x["oa"]: x for x in raw}
core = {}
for cc in sorted({x["cc"] for x in raw}):
    d = get(f"https://api.openalex.org/works?filter=institutions.country_code:{cc.lower()}"
            f"&group_by=authorships.institutions.id&per-page=200")
    for g in d["group_by"]:
        k = g["key"].rsplit("/", 1)[-1]
        if k in ours and ours[k]["cc"] == cc:
            core[k] = g["count"]
    time.sleep(0.3)
for bs in (40, 10, 1):
    miss = [k for k in ours if k not in core]
    for i in range(0, len(miss), bs):
        lote = miss[i:i + bs]
        d = get(f"https://api.openalex.org/works?filter=institutions.id:{'|'.join(lote)}"
                f"&group_by=authorships.institutions.id&per-page=200")
        for g in d["group_by"]:
            k = g["key"].rsplit("/", 1)[-1]
            if k in lote:
                core[k] = g["count"]
        time.sleep(0.3)
lineage = {}
page = 0
while True:
    page += 1
    d = get(f"https://api.openalex.org/institutions?filter=country_code:{P},type:education,works_count:>1000"
            f"&select=id,lineage&per-page=200&page={page}")
    if not d["results"]:
        break
    for r in d["results"]:
        lineage[r["id"].rsplit("/", 1)[-1]] = [x.rsplit("/", 1)[-1] for x in r["lineage"]]
    if len(lineage) >= d["meta"]["count"]:
        break
json.dump({"works_core": core, "lineage": lineage}, open(os.path.join(DATA, "auditoria-openalex.json"), "w"),
          separators=(",", ":"))
print(f"OK works_core={len(core)}/{len(ours)} lineage={len(lineage)}")
