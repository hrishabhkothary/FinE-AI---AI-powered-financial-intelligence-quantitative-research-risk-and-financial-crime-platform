"""Generate docs/api/openapi.json and API_DOCUMENTATION.md from the application's live route table.

Usage (from the FinE_AI folder):
    .venv\\Scripts\\python.exe docs\\build\\build_api_docs.py
Uses the testing configuration (in-memory database): nothing in instance/ is read or changed.
"""
from __future__ import annotations

import json
import sys
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

TAG_TITLES = OrderedDict([
    ("health", "System"), ("me", "System"), ("tasks", "System"), ("openapi.json", "System"),
    ("dashboard", "Executive overview"), ("market", "Markets"), ("macro", "Markets"), ("companies", "Markets"),
    ("signals", "Quant research"), ("strategies", "Backtesting"), ("backtests", "Backtesting"),
    ("portfolios", "Portfolios"), ("optimize", "Portfolios"), ("risk", "Risk"), ("credit", "Risk"),
    ("ml", "Predictive intelligence"), ("fraud", "Fraud detection"), ("aml", "AML monitoring"),
    ("screening", "Sanctions screening"), ("cases", "Investigation cases"), ("copilot", "AI Copilot"),
    ("data", "Data sources"), ("reports", "Reports"), ("admin", "Administration"),
])

INTRO = """# FinE AI REST API

Generated from the application's route table by `docs/build/build_api_docs.py` (FinE AI {version}). The machine-readable
OpenAPI 3.0 specification is in `docs/api/openapi.json` and, for a signed-in user, at `GET /api/v1/openapi.json`.

## Conventions

- **Base path:** `/api/v1`. JSON in, JSON out.
- **Authentication:** the same session cookie (`fine_session`) as the web pages. Sign in through `POST /login`.
- **Permissions:** each operation lists the permission it requires; roles map to permissions (see SECURITY.md).
  Missing permission returns HTTP 403.
- **CSRF:** every `POST`, `PUT`, `PATCH` and `DELETE` needs the header `X-CSRFToken`. The token is in the
  `<meta name="csrf-token">` tag of any signed-in page (and in the login form's `csrf_token` field).
- **Envelope:** success `{{"data": ..., "meta": {{...}}}}`; error `{{"error": {{"code": "...", "message": "..."}}}}`.
  Dates are ISO 8601; undefined numbers are `null`, never `NaN`.
- **Pagination:** list endpoints that page accept `page` (from 1) and `per_page` (up to 200) and return totals in `meta`.
- **Background work:** downloads, model training and detection runs return HTTP 202 with a task; poll
  `GET /api/v1/tasks/{{task_id}}` until its status is `success` or `failed`.
- **Rate limits:** compute-heavy operations (backtests, optimisation, risk, stress, training, detection runs, screening,
  Copilot, data refresh) have per-user limits per minute; exceeding them returns HTTP 429 with `Retry-After`.
- **Status codes:** 200/201 success, 202 accepted (task), 400 bad JSON or CSRF failure, 401 not signed in, 403 forbidden,
  404 not found, 409 conflict (for example no data loaded yet), 413 upload too large, 422 validation error,
  429 rate limited, 5xx server or upstream provider error.

## Example: calling the API from Python

```python
import re
import requests

BASE = "http://127.0.0.1:5000"
s = requests.Session()
login_page = s.get(f"{{BASE}}/login").text
token = re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', login_page).group(1)
s.post(f"{{BASE}}/login", data={{"username": "demo_risk", "password": "<from DEMO_CREDENTIALS.txt>", "csrf_token": token}})

portfolios = s.get(f"{{BASE}}/api/v1/portfolios").json()["data"]
csrf = re.search(r'name="csrf-token" content="([^"]+)"', s.get(f"{{BASE}}/").text).group(1)
risk = s.post(f"{{BASE}}/api/v1/risk/{{portfolios[0]['id']}}/compute", json={{"confidence": 0.99}},
              headers={{"X-CSRFToken": csrf}}).json()
print(risk["data"])
```

## Operations ({count} in total)
"""


def main() -> int:
    from app import create_app
    from app.routes.api import build_openapi

    app = create_app("testing")
    with app.app_context():
        spec = build_openapi(app)
    out_json = ROOT / "docs" / "api" / "openapi.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(spec, indent=2), encoding="utf-8")

    groups: OrderedDict[str, list] = OrderedDict((t, []) for t in dict.fromkeys(TAG_TITLES.values()))
    count = 0
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            count += 1
            title = TAG_TITLES.get(op["tags"][0], op["tags"][0].replace("_", " ").title())
            groups.setdefault(title, []).append((path, method.upper(), op))
    lines = [INTRO.format(version=spec["info"]["version"], count=count)]
    for title, items in groups.items():
        if not items:
            continue
        lines.append(f"\n### {title}\n")
        lines.append("| Method | Path | Purpose | Permission |")
        lines.append("|---|---|---|---|")
        for path, method, op in items:
            purpose = op["summary"].replace("|", "/")
            lines.append(f"| `{method}` | `{path}` | {purpose} | {op.get('x-required-permission', 'none')} |")
    (ROOT / "API_DOCUMENTATION.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {out_json.relative_to(ROOT)} and API_DOCUMENTATION.md ({count} operations)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
