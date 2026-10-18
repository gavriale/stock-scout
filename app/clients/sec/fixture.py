from datetime import date

from app.clients.sec.base import FilingRef, SecFilingClient

# A small synthetic 10-K, NOT a real filing. It mimics the structure that
# makes real 10-Ks awkward to parse: a table of contents that repeats every
# "Item" heading before the real sections start, hidden inline-XBRL
# metadata at the top, and sections written as plain HTML paragraphs.
# Each section uses distinct vocabulary so retrieval tests can tell the
# sections apart.
_FIXTURE_HTML = """
<html><head><title>Annual Report</title><style>p { margin: 0 }</style></head>
<body>
<div style="display:none"><ix:header>ENTITY-METADATA-THAT-MUST-NOT-APPEAR-IN-TEXT</ix:header></div>
<p>UNITED STATES SECURITIES AND EXCHANGE COMMISSION</p>
<p>FORM 10-K ANNUAL REPORT (synthetic fixture document)</p>
<p>TABLE OF CONTENTS</p>
<table>
<tr><td>Item 1.</td><td>Business</td><td>3</td></tr>
<tr><td>Item 1A.</td><td>Risk Factors</td><td>9</td></tr>
<tr><td>Item 3.</td><td>Legal Proceedings</td><td>15</td></tr>
<tr><td>Item 7.</td><td>Management's Discussion and Analysis</td><td>16</td></tr>
<tr><td>Item 7A.</td>
<td>Quantitative and Qualitative Disclosures About Market Risk</td><td>20</td></tr>
</table>

<p>Item 1. Business</p>
<p>We are a company in our theme's supply chain. Our principal products are
enrichment services, reactor fuel components, and related engineering work
for commercial and government customers. We compete on technology, cost,
and our record of reliable delivery over many years of operation.</p>
<p>Our strategy is to expand production capacity, win long-term supply
contracts, and develop next-generation fuel and reactor technology. We
employ several hundred engineers, technicians and operators across our
facilities, and we depend on a specialized supplier base for key inputs.</p>

<p>Item 1A. Risk Factors</p>
<p>Customer concentration is a material risk. A small number of utility and
government customers account for most of our revenue, and the loss of any
one of them would harm our results. Contracts can be delayed or cancelled.</p>
<p>Regulatory risk is significant. Our operations require licenses from
nuclear regulators, and changes in licensing rules, safety requirements or
export controls could increase costs or halt production. We have a history
of net losses and may need additional financing, which may be dilutive.</p>

<p>Item 3. Legal Proceedings</p>
<p>From time to time we are party to routine legal proceedings incidental to
our business. We are not currently party to any proceeding that we believe
would have a material adverse effect on our financial condition or results.</p>

<p>Item 7. Management's Discussion and Analysis of Financial Condition</p>
<p>Revenue grew compared with the prior year, driven by higher volumes under
long-term contracts and improved pricing. Gross margin expanded as fixed
costs were spread over greater output. Operating expenses rose with
headcount and research spending.</p>
<p>Liquidity and capital resources: we ended the year with cash and cash
equivalents sufficient, in our estimate, to fund operations for at least
the next twelve months. Our debt consists of a term loan with covenants
that we were in compliance with at year end.</p>

<p>Item 7A. Quantitative and Qualitative Disclosures About Market Risk</p>
<p>We are exposed to commodity price risk on the raw materials we purchase and
to interest rate risk on our variable-rate borrowings. A hypothetical ten
percent change in interest rates would not have a material effect on us.</p>

<p>Item 8. Financial Statements and Supplementary Data</p>
<p>The financial statements required by this item follow the signature page.</p>
</body></html>
"""


class FixtureSecClient(SecFilingClient):
    """Offline stand-in for EDGAR: returns the same synthetic 10-K for any
    CIK, no network, no contact email needed. Default per Settings.sec_provider.
    """

    name = "fixture"

    async def get_latest_10k_ref(self, cik: str) -> FilingRef:
        return FilingRef(
            cik=cik,
            # Deterministic per CIK, so re-ingesting hits the "already
            # ingested" cache exactly like a real accession number would.
            accession_number=f"{cik}-26-000001",
            form_type="10-K",
            filing_date=date(2026, 3, 1),
            primary_document="fixture-10k.htm",
            source_url=f"fixture://sec/{cik}/fixture-10k.htm",
        )

    async def download_document(self, ref: FilingRef) -> str:
        return _FIXTURE_HTML
