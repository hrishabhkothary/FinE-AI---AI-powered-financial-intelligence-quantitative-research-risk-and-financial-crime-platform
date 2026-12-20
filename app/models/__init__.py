"""SQLAlchemy models. Importing this package registers every table on db.metadata."""
from .core import (  # noqa: F401
    AppSetting, AuditEvent, Conversation, ConversationMessage, ReportArtifact, Role, User, utcnow,
)
from .data import (  # noqa: F401
    DATA_NATURES, Asset, Company, CompanyFact, DataSource, DatasetVersion, IngestionJob,
    MacroObservation, MacroSeries, PriceBar,
)
from .finance import (  # noqa: F401
    BacktestRun, BacktestTrade, CreditExposure, ModelVersion, Portfolio, PortfolioHolding,
    PortfolioTrade, Prediction, RiskReport, Strategy, StressTestRun,
)
from .fincrime import (  # noqa: F401
    Account, AMLAlert, CaseEvent, CaseLink, CaseNote, Customer, DetectionRun, FraudAlert,
    InvestigationCase, ScreeningResult, Transaction, WatchlistEntry,
)
