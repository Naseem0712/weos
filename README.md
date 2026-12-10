# WEOS / CutList V1

One application for designing, costing and quoting fabrication work. The web app
and WoodenMax calculator API share the same WEOS backend and catalogues.

## Run locally

```sh
python -m pip install -r requirements.txt
python run_weos.py
```

Open <http://127.0.0.1:8000/>. Railway runs the same application
(`WEOS.api.main:app`) via `start.sh`. See [DEPLOY.md](DEPLOY.md).

## Repository layout

- `WEOS/website/`: the V1 web interface.
- `WEOS/api/`: the shared backend, including WoodenMax's existing
  `/api/public/package-quote` preview, lookup and save routes.
- `WEOS/factory/`, `WEOS/products/`, `WEOS/templates/`: engineering,
  estimating, quoting, production exports and product definitions.
- `knowledge_base/` and `data/materials/`: shared catalogue data and formula
  references. These folders are not separate applications.
- `WEOS/test_*` and `WEOS/_smoke_*`: regression checks, not application
  entry points. Use isolated test data, never a live data volume.

```sh
python -m WEOS.test_deterministic_v1
python -m unittest WEOS.test_pergola_engine WEOS.test_workshop_export
node WEOS/test_refresh_catalogue.cjs
```
