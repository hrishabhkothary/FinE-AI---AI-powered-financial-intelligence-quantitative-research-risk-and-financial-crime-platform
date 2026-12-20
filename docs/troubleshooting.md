# FinE AI - Troubleshooting

Start with the message shown in the black setup/run window; most problems are explained there. Logs are in
`instance\logs\fine_ai.log` (secrets are redacted). Never disable Windows security features to make FinE AI run - the
fixes below work within normal security settings.

## Setup

| Symptom | Cause | Fix |
|---|---|---|
| `Python 3.14 was not found` | Python missing, another version, or not on PATH | Install Python 3.14 from https://www.python.org/downloads/windows/ with **"Add python.exe to PATH"** ticked, close and reopen the window, run `setup.bat` again. Check with `py -3.14 --version`. |
| `Windows protected your PC` (SmartScreen) | The batch file came from the internet | Click **More info > Run anyway**, or right-click the ZIP > Properties > **Unblock** before extracting, or use PowerShell (below). |
| PowerShell: `running scripts is disabled on this system` | Execution policy for downloaded scripts | Use `setup.bat`, or run once for this session only: `powershell -ExecutionPolicy Bypass -File .\setup.ps1`. No system-wide change is needed. |
| `Package installation failed` | No internet, proxy or firewall | Check the connection. Behind a proxy: `set HTTPS_PROXY=http://proxy-host:port` in the same window, then `setup.bat`. |
| pip says no matching distribution | Not Python 3.14, or 32-bit Python | Install 64-bit Python 3.14; delete the `.venv` folder; run `setup.bat` again. |
| `A required component could not be loaded` | A security policy (for example Smart App Control or an antivirus) blocked a compiled file inside `.venv` | Run `.venv\Scripts\python.exe -c "import flask, sqlalchemy, reportlab, anthropic"` to see which file. Ask your IT team to allow it, or retry after a reboot. If only NumPy / SciPy / scikit-learn are blocked: `.venv\Scripts\python.exe -m pip uninstall -y numpy scipy scikit-learn joblib threadpoolctl` - FinE AI then uses its pure-Python models. |
| Setup stops at a data step | A provider is temporarily unavailable | Setup continues with other sources; run `.venv\Scripts\python.exe manage.py refresh-data` later. For no internet at all: `setup.bat --offline`. |
| Path with spaces or non-English characters | - | Supported. If a tool still misbehaves, extract to a short path such as `C:\Projects`. |

## Starting and signing in

| Symptom | Cause | Fix |
|---|---|---|
| `FinE AI is not set up yet` | `.venv`, `.env` or the database is missing | Run `setup.bat` first. |
| `SECRET_KEY is missing or too short` | `.env` edited by hand or copied from `.env.example` | Run `setup.bat` again (it creates a new key and keeps your other settings). |
| `Could not start the server on 127.0.0.1:5000` | Another program uses the port | Set `SERVER_PORT=5050` in `.env`, start `run.bat`, open http://127.0.0.1:5050. |
| Browser does not open | Default browser not set | Open http://127.0.0.1:5000 yourself. |
| `Invalid username or password` | Wrong password | Copy it from `instance\DEMO_CREDENTIALS.txt`, or reset: `.venv\Scripts\python.exe manage.py reset-password demo_admin`. |
| `temporarily locked` | Five failed attempts | Wait 15 minutes or use `reset-password` (it also unlocks). |
| `Missing or invalid CSRF token` | Page open too long or opened before a restart | Reload the page and try again. |

## Data and pages

| Symptom | Cause | Fix |
|---|---|---|
| `No market data loaded yet` / `Refresh market data first` | Offline setup or provider failure | Data Sources > **Refresh market prices**, or `manage.py refresh-data`. |
| S&P 500 / NASDAQ-100 missing | Keyless FRED access throttled | Add a free `FRED_API_KEY` to `.env` and refresh. |
| A ticker you want is missing | EODHD demo token covers six instruments | Add a Tiingo or EODHD key, or upload a price CSV (Data Sources). |
| ATR or stops unavailable for oil | Close-only data | Expected: these series have no high/low. |
| Data Sources shows a source as `failed` | Provider error recorded in the registry | Read its last error; retry later; check keys in `.env`. |
| A task seems stuck | Only one heavy task (download, training, detection run) runs at a time | Wait for the running task to finish; if it never does, stop and restart `run.bat`. |
| `OpenBLAS error: memory allocation failed` | Very little free memory | Close other applications. FinE AI caps maths-library threads at 2; set `OPENBLAS_NUM_THREADS=1` in `.env` to reduce memory further. |
| Upload rejected | Not `.csv`, too large, or missing columns | Use the templates in `app\static\templates`; `MAX_UPLOAD_MB` controls the size limit. The import report lists every rejected row. |

## AI Copilot

| Symptom | Fix |
|---|---|
| `AI Copilot is not configured` | Add `ANTHROPIC_API_KEY=...` to `.env` and restart `run.bat`. |
| `rejected the configured key (authentication failed)` | The key is wrong or revoked - create a new one in the Claude Console. |
| `rate limit was reached` / `temporarily unavailable` | Wait and retry; Anthropic may be busy or your account limit reached. |
| `configured model was not found` | Set `ANTHROPIC_MODEL` to a model your account can use. |
| Answer refused | The model declined the request; rephrase. Server-side fallback can be switched off with `ANTHROPIC_FALLBACKS=off`. |
| Network error | Check internet access and any proxy (`HTTPS_PROXY`). |

## Tests

| Symptom | Fix |
|---|---|
| `verify.bat` reports failures | Read the failing test name and message; re-run `.venv\Scripts\python.exe -m pytest -q -x` to stop at the first failure. |
| Live tests fail | They depend on the providers being online; FRED keyless access is expected to fail when throttled (reported as an expected failure). |

## Start again from scratch

Stop the server (Ctrl + C), delete `instance\fine_ai.db`, then run `setup.bat`. The demo accounts are recreated with
new passwords and `instance\DEMO_CREDENTIALS.txt` is updated. To reinstall packages, also delete the `.venv` folder.
