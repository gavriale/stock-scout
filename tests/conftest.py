from app.config import settings

# Every test screens with the synthetic provider, whatever `.env` says.
#
# Settings are read from `.env`, so a developer who switches MARKET_DATA_PROVIDER to a real provider
# would otherwise make the whole suite call that provider over the network and get different
# (real) numbers. Tests that want another provider override the `get_market_data_provider`
# dependency instead.
#
# Set here at import time, not in a fixture: module-scoped fixtures (which seed and screen) run
# before function-scoped ones, so a function-scoped fixture would be too late for them.
settings.market_data_provider = "fixture"
