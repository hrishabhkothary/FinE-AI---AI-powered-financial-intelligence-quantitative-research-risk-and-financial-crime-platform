# 17. Testing and Verification

## Testing philosophy

- **Independent references.** Every calculation is tested against something it did not compute itself: a closed-form formula, Python's `statistics` module, NumPy, or scikit-learn when it is installed.
- **Offline and repeatable.** The standard suite needs no internet: it uses an in-memory SQLite database, fixed random seeds (synthetic transaction dates end on the day the tests run), labelled synthetic fixtures and scripted fake HTTP sessions that reproduce each provider's real response format, including failures (timeouts, HTTP 429/5xx, malformed bodies).
- **Live checks are opt-in.** Tests marked `live` contact the real providers only when `--live` is given, so a provider outage never makes the standard suite fail, and a passing offline run is never presented as proof that a provider is online.
- **Truthful reporting.** Results below are read by the documentation builder from the JUnit XML and coverage JSON files written by the actual runs. A skipped test is reported as skipped, never as passed.

## Test suites

| Suite (folder) | File | What it proves (examples) |
|---|---|---|
| Unit - quantitative (`tests/unit`) | `test_quant.py` | Statistics match the standard library; quantiles match NumPy's linear method; Cholesky/OLS solve known systems; SMA/EMA/RSI/Bollinger/ATR known values; indicators are causal; no strategy can look ahead; buy-and-hold equals the price path net of costs; cash never negative; stop-loss fills at the gap open; close-only data produces a warning; metric definitions. |
| Unit - portfolio and risk | `test_portfolio_risk.py` | Average-cost P&L; time-weighted returns exclude cash flows; exact projection onto the bounded simplex; optimisers respect bounds and reject infeasible inputs; minimum variance beats equal weight; risk parity equalises contributions; parametric VaR equals the closed form; Monte Carlo is close to parametric for Gaussian inputs; Euler contributions sum to one; VaR exception counting; stress shocks scale correctly; worst-window replay; credit parsing excludes protected attributes; grades, ECL and KS. |
| Unit - ML and financial crime | `test_ml_fincrime.py` | ROC-AUC and average precision equal scikit-learn's; threshold selection; QLIKE; pure-Python ridge and logistic agree with references; chronological split has purge gaps; walk-forward folds are expanding and ordered; permutation importance ranks the informative feature; every fraud rule and AML typology fires on crafted patterns; fraud features never include the transaction being scored; rules can be disabled and reconfigured; entity scores are attributable; name normalisation, Jaro-Winkler and alias matching. |
| Integration - providers (`tests/integration`) | `test_providers.py` | Retries on server errors but not client errors; typed rate-limit and timeout errors; secrets redacted from URLs in errors; disk cache; parsers for EODHD, Tiingo, Alpha Vantage, Cboe, EIA, FRED, Treasury, Fed H.10, BLS, World Bank, SEC and OFAC. |
| Integration - public datasets | `test_public_datasets.py` | ULB credit-card loader: streaming ARFF parser reports bad rows; download is checksum-verified and leaves no partial file; ingestion is idempotent. |
| Integration - data and services | `test_data_and_services.py` | Idempotent price upserts with revisions; CSV import quality reports and duplicate-file detection; portfolios, access control and paper trading; risk, stress and reports; backtest persistence and comparison; model training, versioning and reload; fraud runs preserve analyst decisions; AML alerts and entity scores; screening outcome states; case lifecycle and audit trail; every report format. |
| Integration - Copilot and migrations | `test_copilot_and_migrations.py` | The tool loop executes only allowlisted tools and cites sources (scripted Anthropic client); refusal and error mapping; not-configured state; permission-aware tools; Alembic upgrade, downgrade and re-upgrade, and the migrated schema matches the models. |
| Application (`tests/application`) | `test_app.py` | Health endpoint reveals no configuration; login, logout and lockout; all 15 pages render; viewer restrictions on pages and API; validation, pagination and error format; OpenAPI generated from the routes; end-to-end API workflow; CSV upload. |
| Security (`tests/security`) | `test_security.py` | CSRF enforced; security headers and cookie flags; open redirects blocked; report path traversal blocked; SQL-injection strings inert; rate limiting (HTTP 429); upload size limit; secrets never returned or logged; scrypt password hashes; weak passwords rejected; an administrator cannot lock themselves out. |
| Live (opt-in) | `test_live.py` | Real endpoints reachable and formats unchanged: EODHD demo token, Cboe VIX, EIA oil mirror, Treasury / Fed H.10 / World Bank, SEC ticker map, OFAC SDN list, FRED keyless (best effort, expected to fail when throttled). |

## How to run the checks yourself

Run these from the `FinE_AI` folder.

| Command | What it does |
|---|---|
| `verify.bat` | Installation self-check plus the full offline test suite. |
| `.venv\Scripts\python.exe -m pytest -q` | Offline test suite only. |
| `.venv\Scripts\python.exe -m pytest tests\unit -q` | One folder of tests. |
| `.venv\Scripts\python.exe -m pytest --live tests\integration\test_live.py` | Real-provider checks (needs internet). |
| `.venv\Scripts\python.exe -m coverage run -m pytest -q` then `.venv\Scripts\python.exe -m coverage report` | Statement coverage of the `app` package. |
| `.venv\Scripts\python.exe scripts\verification\http_smoke.py` | Every page and API endpoint against your own database (no server needed). |
| `.venv\Scripts\python.exe scripts\verification\ui_smoke.py` | Every page in a real headless browser (Edge or Chrome); start `run.bat` first. |

## Results of this build

{{results_intro}}

[[table:test_env]]

[[table:tests]]

[[table:coverage]]

[[table:live]]

[[table:smoke]]

## What was not tested

- **Live Anthropic API calls.** No API key was available while building. The Copilot's tool loop, refusal handling and error mapping were tested with a scripted client that returns the same structures as the Anthropic SDK; the first real call happens when you add your key. No Copilot answer in this documentation was produced by the API.
- **PostgreSQL server.** The PostgreSQL driver and SQLAlchemy dialect were verified to load; migrations, queries and backups were exercised on SQLite only.
- **Deployment.** Gunicorn, Linux, reverse proxies and HTTPS (Chapter 16) are guidance and were not executed.
- **Keyed providers.** Tiingo, Alpha Vantage, keyed EODHD and keyed FRED were tested only with fixtures in their documented formats.
- **ULB credit-card data.** {{ulb_status}}
- **Browsers.** The UI smoke test used headless Microsoft Edge (Chromium). Firefox and Safari were not tested.
- **Load and penetration testing.** Not performed. The platform is designed for a single analyst or a small team; the security tests cover the controls listed above, not every possible attack.
- **Accessibility.** Semantic HTML, form labels, keyboard-reachable controls and a colour-blind-checked chart palette were used, but no formal WCAG audit was carried out.
- **Model usefulness.** Models were evaluated on public or synthetic data only; none was validated on a financial institution's data.

# 18. Future Enhancements

Listed roughly in order of value for a real deployment.

| Area | Enhancement | Why it matters |
|---|---|---|
| Data | Licensed intraday and real-time feeds; corporate-action and delisting data; point-in-time fundamentals | Removes survivorship and look-ahead risk in research; enables intraday risk. |
| Scale | Dedicated task queue (for example Celery or RQ with Redis), PostgreSQL as the default database, object storage for reports | Several heavy jobs at once; many users; durable artefacts. |
| Quant research | Market-impact cost models, intraday backtests, walk-forward parameter optimisation, Black-Litterman and CVaR optimisation, factor risk models | More realistic net performance and portfolio construction. |
| Risk | Kupiec and Christoffersen VaR backtests, filtered historical simulation and GARCH volatility, liquidity-adjusted VaR, IFRS 9 staging with 12-month and lifetime PD | Regulatory-grade model validation and accounting alignment. |
| Machine learning | Experiment tracking, SHAP explanations, conformal prediction intervals, champion/challenger promotion, scheduled drift alerts, fairness metrics for credit models | Stronger model risk management (SR 11-7 style). |
| Financial crime | Transaction-network graph analytics, entity resolution, adverse-media screening, more sanctions lists (UN, EU, UK), four-eyes approval, case SLAs, disposition feedback into rule tuning | Fewer false positives and a complete investigation workflow. |
| AI Copilot | Streaming answers, prompt caching, retrieval over user-uploaded policies, an evaluation set of reference questions, per-user cost budgets | Faster, cheaper and measurably reliable answers. |
| Security | Single sign-on (OIDC/SAML), multi-factor authentication, field-level encryption, SIEM export, secrets-vault integration, tamper-evident audit log | Enterprise identity and evidence requirements. |
| Engineering | Container images, CI pipeline running `verify.bat`-equivalent checks on every change, infrastructure as code, accessibility audit, internationalisation | Repeatable releases and wider adoption. |

# 19. Glossary

| Term | Meaning |
|---|---|
| Adjusted close | Closing price corrected for splits and dividends, so returns across those events are comparable. |
| Alembic / migration | Versioned scripts that create or change database tables in a controlled, reversible order. |
| AML | Anti-money laundering: detecting and reporting attempts to disguise the origin of illicit funds. |
| API / REST | Application programming interface; here, JSON over HTTP under `/api/v1`. |
| ATR | Average True Range: average daily price range including gaps; needs genuine high/low data. |
| Audit trail | Append-only record of who did what and when. |
| Backtest | Simulation of a trading rule on historical data with explicit execution and cost assumptions. |
| Basis point (bp) | One hundredth of a percent (0.01%). |
| Beta | Sensitivity of an asset's returns to the benchmark's returns. |
| Bollinger Bands | Moving average plus and minus k standard deviations. |
| BM25 | Ranking function used for keyword retrieval of documentation passages. |
| CAGR | Compound annual growth rate. |
| Chronological split / purge gap | Train, validation and test periods in time order, separated by a gap of at least the forecast horizon so labels cannot overlap. |
| CSRF | Cross-site request forgery; blocked with per-session tokens. |
| CSP | Content Security Policy: browser rules restricting where scripts and other content may load from. |
| Drawdown | Fall from the running peak; maximum drawdown is the worst such fall. |
| EAD / LGD / PD / ECL | Exposure at default, loss given default, probability of default, expected credit loss (ECL = PD × LGD × EAD). |
| Efficient frontier | Portfolios with the lowest risk for each level of expected return. |
| EOD | End of day: one price record per trading day. |
| Euler risk contribution | Share of portfolio volatility attributable to each position; shares sum to 100%. |
| Expected Shortfall (ES / CVaR) | Average loss in the worst (1 - confidence) share of outcomes. |
| Fan-in / fan-out | Many senders to one account / one account to many beneficiaries in a short period. |
| FATF | Financial Action Task Force, the global standard-setter for AML. |
| Gini / KS | Credit-model discrimination measures: Gini = 2 × AUC - 1; KS = maximum separation of good and bad score distributions. |
| HHI | Herfindahl-Hirschman index: sum of squared weights, a concentration measure. |
| Isolation Forest | Unsupervised anomaly detector that isolates unusual points with random splits. |
| Jaro-Winkler | String-similarity measure that rewards matching prefixes; used for name screening. |
| KYC | Know your customer: identity and profile information collected at onboarding. |
| Look-ahead bias | Using information that would not have been available at decision time. |
| MACD | Moving average convergence divergence: difference of two EMAs with a signal line. |
| Monte Carlo | Estimating a distribution by simulating many random scenarios. |
| OFAC SDN | U.S. Treasury list of Specially Designated Nationals and Blocked Persons. |
| OHLCV | Open, high, low, close, volume. |
| ORM | Object-relational mapper (SQLAlchemy): Python classes mapped to database tables. |
| Paper trading | Simulated orders against stored prices with simulated cash. |
| Permutation importance | Drop in model quality when one feature's values are shuffled. |
| Precision / recall | Share of alerts that are true / share of true cases that are alerted. |
| Prompt injection | Text in data that tries to give instructions to an AI model; treated as untrusted data. |
| PSI | Population Stability Index: measures drift between a reference and a recent distribution. |
| QLIKE | Loss function for volatility forecasts that is robust to noisy volatility proxies. |
| RBAC | Role-based access control: permissions granted through roles. |
| Risk parity | Portfolio in which each asset contributes equally to total risk. |
| ROC-AUC | Probability that a random positive case is scored above a random negative case. |
| RSI | Relative Strength Index: momentum oscillator between 0 and 100. |
| Sharpe / Sortino ratio | Excess return per unit of volatility / per unit of downside volatility. |
| Slippage | Difference between the expected and the actual execution price. |
| Stress test | Portfolio revaluation under a severe but plausible scenario. |
| Structuring | Splitting cash amounts to stay below a reporting threshold. |
| Synthetic data | Generated data with known labels; never presented as observed data. |
| Time-weighted return | Return that removes the effect of deposits and withdrawals. |
| Tool use | An AI model requesting that the application run a predefined function and return its result. |
| Typology | A recognised pattern of financial crime. |
| VaR | Value at Risk: loss not exceeded with a given confidence over a given horizon. |
| Virtual environment | Project-private Python package folder (`.venv`). |
| Walk-forward validation | Repeated train-then-test on successive time windows. |
| WSGI | Python web-server interface; Waitress and Gunicorn are WSGI servers. |

# 20. References

All links were chosen from the official sites of the organisations concerned. Data sources are listed from the platform's own source registry.

## Data sources

[[table:source_refs]]

## Software and documentation

| Component | Official documentation |
|---|---|
| Python | https://docs.python.org/3.14/ |
| Flask | https://flask.palletsprojects.com/ |
| SQLAlchemy | https://docs.sqlalchemy.org/ |
| Alembic / Flask-Migrate | https://alembic.sqlalchemy.org/ and https://flask-migrate.readthedocs.io/ |
| Flask-Login / Flask-WTF | https://flask-login.readthedocs.io/ and https://flask-wtf.readthedocs.io/ |
| Waitress | https://docs.pylonsproject.org/projects/waitress/ |
| ReportLab | https://docs.reportlab.com/ |
| NumPy / SciPy / scikit-learn | https://numpy.org/doc/ - https://docs.scipy.org/doc/scipy/ - https://scikit-learn.org/stable/ |
| Requests | https://requests.readthedocs.io/ |
| pytest / coverage.py | https://docs.pytest.org/ and https://coverage.readthedocs.io/ |
| Chart.js / Bootstrap | https://www.chartjs.org/docs/ and https://getbootstrap.com/docs/ |
| Anthropic Claude API | https://platform.claude.com/docs/en/about-claude/models/overview and https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview |
| Anthropic Python SDK | https://github.com/anthropics/anthropic-sdk-python |
| OWASP | https://owasp.org/www-project-top-ten/ and https://owasp.org/www-project-top-10-for-large-language-model-applications/ |

## Methods, standards and datasets

- Markowitz, H. (1952). Portfolio Selection. *The Journal of Finance*, 7(1), 77-91.
- Sharpe, W. F. (1966). Mutual Fund Performance. *The Journal of Business*, 39(1), 119-138.
- Sortino, F. A., & Price, L. N. (1994). Performance Measurement in a Downside Risk Framework. *The Journal of Investing*, 3(3), 59-64.
- Wilder, J. W. (1978). *New Concepts in Technical Trading Systems*. Trend Research.
- Bollinger, J. (2001). *Bollinger on Bollinger Bands*. McGraw-Hill.
- Maillard, S., Roncalli, T., & Teïletche, J. (2010). The Properties of Equally Weighted Risk Contribution Portfolios. *The Journal of Portfolio Management*, 36(4), 60-70.
- Artzner, P., Delbaen, F., Eber, J.-M., & Heath, D. (1999). Coherent Measures of Risk. *Mathematical Finance*, 9(3), 203-228.
- Jorion, P. (2007). *Value at Risk: The New Benchmark for Managing Financial Risk* (3rd ed.). McGraw-Hill.
- Efron, B. (1979). Bootstrap Methods: Another Look at the Jackknife. *The Annals of Statistics*, 7(1), 1-26.
- Basel Committee on Banking Supervision (1996). Supervisory framework for the use of "backtesting" in conjunction with the internal models approach to market risk capital requirements. https://www.bis.org/publ/bcbs22.htm
- Basel Committee on Banking Supervision (2006). International Convergence of Capital Measurement and Capital Standards (Basel II). https://www.bis.org/publ/bcbs128.htm
- Corsi, F. (2009). A Simple Approximate Long-Memory Model of Realized Volatility. *Journal of Financial Econometrics*, 7(2), 174-196.
- Patton, A. J. (2011). Volatility Forecast Comparison Using Imperfect Volatility Proxies. *Journal of Econometrics*, 160(1), 246-256.
- López de Prado, M. (2018). *Advances in Financial Machine Learning*. Wiley.
- Breiman, L. (2001). Random Forests. *Machine Learning*, 45(1), 5-32.
- Friedman, J. H. (2001). Greedy Function Approximation: A Gradient Boosting Machine. *The Annals of Statistics*, 29(5), 1189-1232.
- Liu, F. T., Ting, K. M., & Zhou, Z.-H. (2008). Isolation Forest. *Proceedings of the 8th IEEE International Conference on Data Mining*, 413-422.
- Hanley, J. A., & McNeil, B. J. (1982). The Meaning and Use of the Area under a Receiver Operating Characteristic (ROC) Curve. *Radiology*, 143(1), 29-36.
- Siddiqi, N. (2006). *Credit Risk Scorecards: Developing and Implementing Intelligent Credit Scoring*. Wiley.
- Jaro, M. A. (1989). Advances in Record-Linkage Methodology as Applied to Matching the 1985 Census of Tampa, Florida. *Journal of the American Statistical Association*, 84(406), 414-420.
- Winkler, W. E. (1990). String Comparator Metrics and Enhanced Decision Rules in the Fellegi-Sunter Model of Record Linkage. *Proceedings of the Section on Survey Research Methods*, American Statistical Association, 354-359.
- Robertson, S., & Zaragoza, H. (2009). The Probabilistic Relevance Framework: BM25 and Beyond. *Foundations and Trends in Information Retrieval*, 3(4), 333-389.
- Board of Governors of the Federal Reserve System (2011). SR 11-7: Guidance on Model Risk Management. https://www.federalreserve.gov/supervisionreg/srletters/sr1107.htm
- Financial Action Task Force. The FATF Recommendations and high-risk jurisdiction lists. https://www.fatf-gafi.org/
- IFRS Foundation. IFRS 9 Financial Instruments. https://www.ifrs.org/issued-standards/list-of-standards/ifrs-9-financial-instruments/
- Dal Pozzolo, A., Caelen, O., Johnson, R. A., & Bontempi, G. (2015). Calibrating Probability with Undersampling for Unbalanced Classification. *IEEE Symposium Series on Computational Intelligence (CIDM)*.
- Hofmann, H. (1994). Statlog (German Credit Data). UCI Machine Learning Repository. https://doi.org/10.24432/C5NC77
- Altman, E., Blanuša, J., von Niederhäusern, L., Egressy, B., Anghel, A., & Atasu, K. (2023). Realistic Synthetic Financial Transactions for Anti-Money Laundering Models. *NeurIPS 2023 Datasets and Benchmarks Track*.
- Lopez-Rojas, E. A., Elmir, A., & Axelsson, S. (2016). PaySim: A Financial Mobile Money Simulator for Fraud Detection. *28th European Modeling and Simulation Symposium*.
- Percival, C., & Josefsson, S. (2016). The scrypt Password-Based Key Derivation Function. RFC 7914. https://www.rfc-editor.org/rfc/rfc7914
