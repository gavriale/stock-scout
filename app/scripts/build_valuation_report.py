"""Write a company's valuation report as a Markdown file.

    python -m app.scripts.build_valuation_report TSLA
    python -m app.scripts.build_valuation_report TSLA --short --price 400
    python -m app.scripts.build_valuation_report TSLA --cik 0001318605 --name Tesla

Writes reports/<TICKER>-<YYYY-MM-DD>.md (that folder is git-ignored). Reads SEC (one request, with
SEC_CONTACT_EMAIL in the User-Agent) and the price provider (PRICE_PROVIDER); no model is called
unless --ai is given (then VALUATION_AI_PROVIDER decides: claude spends money, see
config/valuation_ai.yaml). With --ai a JSON copy of the report is written next to the Markdown.
The company must be in the database (seed the universe first).
"""

import argparse
import asyncio
import dataclasses
import json
from pathlib import Path

from app.clients.market_data.prices import get_price_provider
from app.clients.sec import get_sec_client
from app.db.base import SessionLocal
from app.schemas.valuation import OverrideIn, ValuationRequest
from app.services.report_markdown import render_markdown
from app.services.valuation_service import build_report_for, build_valuation_report

OUT_DIR = Path("reports")


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("ticker")
    parser.add_argument("--cik", help="the company's CIK, for a ticker that is not in the database")
    parser.add_argument("--name", help="the company's name (with --cik)")
    parser.add_argument("--short", action="store_true", help="drop each step's why and pitfall")
    parser.add_argument("--price", type=float, help="use this price instead of the quote")
    parser.add_argument(
        "--ai",
        action="store_true",
        help="add the Claude step (research, assumptions, written text); costs money with claude",
    )
    parser.add_argument(
        "--overrides",
        help='assumption overrides as JSON, e.g. \'{"A2": {"value": 0.12, "reason": "..."}}\'',
    )
    args = parser.parse_args()
    request = ValuationRequest(
        price=args.price,
        overrides={k: OverrideIn(**v) for k, v in json.loads(args.overrides or "{}").items()},
    )
    db = SessionLocal()
    try:
        if args.cik:
            report = await build_report_for(
                db,
                get_sec_client(),
                get_price_provider(),
                args.ticker.upper(),
                args.name or args.ticker.upper(),
                args.cik.zfill(10),
                request,
                use_ai=args.ai,
                cost_report=print,
            )
        else:
            report = await build_valuation_report(
                db,
                get_sec_client(),
                get_price_provider(),
                args.ticker,
                request,
                use_ai=args.ai,
                cost_report=print,
            )
    finally:
        db.close()
    OUT_DIR.mkdir(exist_ok=True)
    path = OUT_DIR / f"{report.ticker}-{report.as_of.isoformat()}.md"
    path.write_text(render_markdown(report, "short" if args.short else "full"), encoding="utf-8")
    if args.ai:  # the structured copy, for comparing with another report
        json_path = path.with_suffix(".json")
        json_path.write_text(
            json.dumps(dataclasses.asdict(report), default=str, indent=1), encoding="utf-8"
        )
    print(f"{report.ticker}: {len(report.steps)} steps -> {path}")


if __name__ == "__main__":
    asyncio.run(main())
