"""Save a company's latest 10-K as an HTML file, for the retrieval evaluation.

    python -m app.scripts.fetch_filing_html LEU

Writes data/eval/real/<ticker>_10k.html (that folder is git-ignored: real filings
are public but large, and re-downloadable with this command). One request to SEC,
sent with your SEC_CONTACT_EMAIL in the User-Agent as their fair-access policy asks.
"""

import argparse
import asyncio
from pathlib import Path

from app.clients.sec.edgar import EdgarSecClient
from app.config import settings

OUT_DIR = Path("data/eval/real")


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("ticker")
    parser.add_argument("--cik", required=True, help="the company's CIK, as stored in the database")
    args = parser.parse_args()
    if not settings.sec_contact_email:
        raise SystemExit(
            "Set SEC_CONTACT_EMAIL first: SEC requires every client to identify itself."
        )

    client = EdgarSecClient()
    ref = await client.get_latest_10k_ref(args.cik)
    html = await client.download_document(ref)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUT_DIR / f"{args.ticker.lower()}_10k.html"
    path.write_text(html, encoding="utf-8")
    print(f"{ref.accession_number} filed {ref.filing_date}: {len(html):,} characters -> {path}")


if __name__ == "__main__":
    asyncio.run(main())
