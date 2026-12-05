from functools import lru_cache
from pathlib import Path

import yaml

from app.config import settings
from app.services.config_models import (
    BriefConfig,
    FinancialMetricsConfig,
    ValuationAiConfig,
    ValuationHistoryConfig,
    ValuationModelConfig,
)


@lru_cache
def load_financial_metrics_config() -> FinancialMetricsConfig:
    path = Path(settings.financial_metrics_config_path)
    return FinancialMetricsConfig.model_validate(yaml.safe_load(path.read_text()))


@lru_cache
def load_valuation_history_config() -> ValuationHistoryConfig:
    path = Path(settings.valuation_history_config_path)
    return ValuationHistoryConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


@lru_cache
def load_valuation_model_config() -> ValuationModelConfig:
    path = Path(settings.valuation_model_config_path)
    return ValuationModelConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


@lru_cache
def load_brief_config() -> BriefConfig:
    path = Path(settings.brief_config_path)
    return BriefConfig.model_validate(yaml.safe_load(path.read_text()))


@lru_cache
def load_valuation_ai_config() -> ValuationAiConfig:
    path = Path(settings.valuation_ai_config_path)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data["budget_abort_usd"] = data.pop("budget")["abort_usd"]  # flatten: one number, one name
    return ValuationAiConfig.model_validate(data)
