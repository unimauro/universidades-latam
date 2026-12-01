# Ranking de Universidades de Latinoamérica y España

Ranking **bibliométrico, abierto y reproducible** de ~880 universidades de la región (21 países), construido solo con datos abiertos (OpenAlex CC0 + SCImago SJR).

**Live:** https://unimauro.github.io/universidades-latam/
**Corte de datos:** OpenAlex al 1-dic-2026 · SCImago SJR 2025 (la edición más reciente).

Índice de impacto ponderado (anti-volumen inflado), %Q1-Q2 (complementario), ranking por país, mapa, comparador. Cada número se puede reproducir con la API pública de OpenAlex. Mide producción e impacto de investigación; no docencia ni calidad institucional.

Exploratorio e independiente, no oficial. Léase junto a Leiden Ranking Open y SCImago. Construido por Carlos Cárdenas (@unimauro).

## Reproducir (venv `~/.venvs/universidades-latam`: requests, pandas, pyarrow)

```bash
PY=~/.venvs/universidades-latam/bin/python
$PY etl/pull_base.py            # entidades OpenAlex -> data/universidades-latam-raw.json
$PY etl/auditar.py              # works /works (sin xpac) + lineage -> data/auditoria-openalex.json
$PY etl/construir.py 2026-12-01 # índice, exclusiones, puesto -> data/universidades.json
cd etl && $PY enriquecer.py --paises PE --top 20 --refrescar   # %Q1, N&S, investigadores
```

- Exclusiones manuales con motivo: `data/clasificacion.json`. Nombres en español (Perú): `data/nombres-es.json`.
- Sin API key, OpenAlex da una cuota diaria pequeña **compartida por IP** (~1.000 créditos) y no permite `cursor=`. Con key gratuita (`OPENALEX_API_KEY`) sube a ~$1/día; los scripts la leen del entorno. No se envía correo personal en las requests.
- Pendientes y decisiones: `BACKLOG.md`.
