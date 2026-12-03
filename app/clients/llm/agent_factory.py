from app.clients.llm.agent_model import AgentModel
from app.clients.llm.claude_agent import ClaudeAgentModel
from app.clients.llm.fake_agent import CannedAgentModel
from app.config import settings
from app.services.config_models import ValuationAiConfig


def get_agent_model(config: ValuationAiConfig) -> AgentModel | None:
    """The model for the valuation report's Claude step, or None when VALUATION_AI_PROVIDER is
    "off" (the default: the report is then pure arithmetic and nothing is spent)."""
    if settings.valuation_ai_provider == "claude":
        return ClaudeAgentModel(config)
    if settings.valuation_ai_provider == "fake":
        return CannedAgentModel()
    return None
