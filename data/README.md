# data/

| Path | Contents |
|---|---|
| `demo/uci_german_credit/` | Statlog (German Credit Data), bundled unmodified under CC BY 4.0 with `ATTRIBUTION.md` |
| `DATASET_MANIFEST.json` | Bundled files with SHA-256 checksums, and every dataset loaded at runtime with its licence |

Everything else is downloaded at runtime into `instance/raw/` and `instance/cache/` (never part of the package),
or generated locally and labelled SYNTHETIC. See `DATA_SOURCES.md` for sources, licences and limitations.

Regenerate the manifest after changing bundled files:

```
.venv\Scripts\python.exe docs\build\build_data_docs.py
```
