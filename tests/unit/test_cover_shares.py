"""Reading the cover-page share count from a filing's inline XBRL (several share classes)."""

import asyncio
from datetime import date

import httpx
import pytest

from app.clients.sec.edgar import EdgarSecClient
from app.services.cover_shares import cover_share_count


def context(id: str, instant: str, member: str | None = None) -> str:
    segment = (
        f'<xbrli:segment><xbrldi:explicitMember dimension="us-gaap:StatementClassOfStockAxis">'
        f"{member}</xbrldi:explicitMember></xbrli:segment>"
        if member
        else ""
    )
    return (
        f'<xbrli:context id="{id}"><xbrli:entity><xbrli:identifier scheme="x">1</xbrli:identifier>'
        f"{segment}</xbrli:entity><xbrli:period><xbrli:instant>{instant}</xbrli:instant>"
        f"</xbrli:period></xbrli:context>"
    )


def fact(
    ctx: str, text: str, scale: str = "0", name: str = "dei:EntityCommonStockSharesOutstanding"
) -> str:
    return (
        f'<ix:nonFraction name="{name}" contextRef="{ctx}" unitRef="shares" '
        f'decimals="0" scale="{scale}">{text}</ix:nonFraction>'
    )


def filing(*parts: str) -> str:
    header = f"<ix:header><ix:resources>{parts[0]}</ix:resources></ix:header>"
    return f"<html><body>{header}{''.join(parts[1:])}</body></html>"


def test_the_classes_are_added_up_when_each_carries_a_class_dimension() -> None:
    html = filing(
        context("c1", "2026-12-01", "pl:ClassAMember")
        + context("c2", "2026-12-01", "pl:ClassBMember"),
        "<p>Class A: "
        + fact("c1", "300,000,000")
        + " Class B: "
        + fact("c2", "12,500,000")
        + "</p>",
    )

    found = cover_share_count(html)

    assert found is not None
    assert found.value == 312_500_000 and found.as_of == date(2026, 12, 1)
    assert found.classes == {"pl:ClassAMember": 300_000_000, "pl:ClassBMember": 12_500_000}


def test_a_total_without_a_class_dimension_is_used_as_it_is() -> None:
    html = filing(context("c1", "2026-11-20"), fact("c1", "1,000"))

    found = cover_share_count(html)

    assert found is not None and found.value == 1000 and found.classes == {}


def test_a_total_wins_over_classes_so_nothing_is_counted_twice() -> None:
    html = filing(
        context("t", "2026-11-20")
        + context("a", "2026-11-20", "x:A")
        + context("b", "2026-11-20", "x:B"),
        fact("t", "100") + fact("a", "60") + fact("b", "40"),
    )

    found = cover_share_count(html)

    assert found is not None and found.value == 100


def test_scale_is_applied_and_a_class_counted_on_two_dates_is_counted_once() -> None:
    html = filing(
        context("old", "2026-03-01", "x:A") + context("new", "2026-12-01", "x:A"),
        fact("old", "250,000", scale="3") + fact("new", "260,000", scale="3"),
    )

    found = cover_share_count(html)

    assert found is not None and found.value == 260_000_000  # the newest, in thousands


def test_other_tags_words_and_dashes_are_ignored_and_nothing_readable_gives_none() -> None:
    html = filing(
        context("c1", "2026-12-01", "x:A"),
        fact("c1", "5,000", name="us-gaap:CommonStockSharesOutstanding")
        + fact("c1", "none")
        + fact("c1", "—"),
    )

    assert cover_share_count(html) is None
    assert cover_share_count("<html><body>No XBRL here.</body></html>") is None


def test_the_newest_10q_and_10k_are_listed_newest_first_and_amendments_skipped() -> None:
    submissions = {
        "filings": {
            "recent": {
                "form": ["8-K", "10-Q", "10-K/A", "10-K", "10-Q"],
                "accessionNumber": ["a1", "a2", "a3", "a4", "a5"],
                "filingDate": [
                    "2026-12-05",
                    "2026-12-01",
                    "2026-06-02",
                    "2026-03-01",
                    "2025-12-01",
                ],
                "primaryDocument": ["8k.htm", "q.htm", "ka.htm", "k.htm", "q0.htm"],
            }
        }
    }
    client = EdgarSecClient(
        contact_email="t@example.com",
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=submissions)),
    )

    refs = asyncio.run(client.get_recent_filing_refs("1836833", ("10-Q", "10-K"), limit=2))

    assert [(r.form_type, r.accession_number) for r in refs] == [("10-Q", "a2"), ("10-K", "a4")]
    assert refs[0].source_url.endswith("/1836833/a2/q.htm")


@pytest.mark.parametrize("forms", [(), ("20-F",)])
def test_no_matching_filing_gives_an_empty_list(forms: tuple[str, ...]) -> None:
    client = EdgarSecClient(
        contact_email="t@example.com",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={"filings": {"recent": {"form": ["10-K"]}}})
        ),
    )
    assert asyncio.run(client.get_recent_filing_refs("1", forms)) == []
