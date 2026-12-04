"""An offline stand-in for Claude that answers the three stages of the valuation report's Claude
step with canned, valid replies (VALUATION_AI_PROVIDER=fake). It reads which stage is asked from the
`[stage:...]` tag at the start of the system prompt. The text it writes contains no numbers, so it
passes the number check; the point is to exercise the whole pipeline without a key or a cent.
"""

import json
import re
from typing import Any

from app.clients.llm.agent_model import AgentModel, ModelTurn, Usage, text_turn, tool_turn


def _tool_results(messages: list[dict[str, Any]]) -> list[str]:
    out: list[str] = []
    for m in messages:
        if m["role"] == "user" and isinstance(m["content"], list):
            out += [
                str(b.get("content", "")) for b in m["content"] if b.get("type") == "tool_result"
            ]
    return out


class CannedAgentModel(AgentModel):
    name = "fake:canned"

    async def turn(
        self,
        system: list[dict[str, Any]],
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 4096,
    ) -> ModelTurn:
        stage = re.match(r"\[stage:(\w+)\]", system[0]["text"])
        kind = stage.group(1) if stage else ""
        usage = Usage(input_tokens=1000, output_tokens=300)
        if kind == "research":
            return self._research(messages, usage)
        if kind == "assumptions":
            return text_turn(json.dumps({"adjustments": {}, "bear": {}, "bull": {}}), usage)
        if kind == "writer":
            return self._writer(messages, usage)
        return text_turn("{}", usage)

    def _research(self, messages: list[dict[str, Any]], usage: Usage) -> ModelTurn:
        results = _tool_results(messages)
        if not results:
            return tool_turn(
                [
                    ("t1", "search_filing", {"query": "what the company sells", "item": "1"}),
                    ("t2", "search_filing", {"query": "principal risks", "item": "1A"}),
                    ("t3", "search_filing", {"query": "why revenue changed", "item": "7"}),
                    ("t4", "get_computed_results", {}),
                ],
                usage,
            )
        label = next(
            (m.group(1) for r in results if (m := re.search(r"\[(\d{1,2}[AB]?\.\d+)\]", r))),
            "computed",
        )
        anomaly_ids: list[str] = []
        for r in results:
            try:
                anomaly_ids = [a["id"] for a in json.loads(r)["anomalies"]]
                break
            except (ValueError, KeyError, TypeError):
                continue
        data = {
            "business": {
                "what_it_does": "The company sells products to customers (canned reply).",
                "how_it_makes_money": "It earns revenue from those sales (canned reply).",
                "citations": [label],
            },
            "risks": [
                {
                    "risk": f"Canned risk {i}",
                    "evidence": "Canned evidence.",
                    "assumption_id": "A2",
                    "stressed_value": 0.05,
                    "reason": "Canned reason.",
                    "citation": label,
                }
                for i in (1, 2, 3)
            ],
            "moat": {
                "rating": "narrow",
                "rating_reason": (
                    "Canned reasoning that is long enough to be accepted by the check. "
                    "It weighs the return on capital against the brand."
                ),
                "sources": [
                    {"source": "intangibles and brand", "applies": "Partly", "evidence": "Canned."}
                ],
                "threats": ["Canned threat."],
                "second_opinion": None,
            },
            "anomalies": [
                {"anomaly_id": i, "explanation": "Canned explanation.", "citation": "computed"}
                for i in anomaly_ids
            ],
        }
        return tool_turn([("s1", "submit_research", data)], usage)

    def _writer(self, messages: list[dict[str, Any]], usage: Usage) -> ModelTurn:
        text = messages[0]["content"][0]["text"]
        data = json.loads(text[text.index("{") :])
        blocks = {
            id: {
                "what_we_do": "Canned: what this step does.",
                "why": "Canned: why this step matters.",
                "what_it_means": "Canned: what the result means.",
                "pitfall": "Canned: how this can mislead.",
                "next": "Canned: on to the next step.",
            }
            for id in data["block_ids"]
        }
        reply = {
            "opening": {
                "graham_phrase": "well short of Graham's threshold",
                "main_risk": "a canned risk",
                "what_company_does": "Canned: what the company does.",
                "whats_special": "Canned: what is special about this case.",
                "unusual_event": None,
                "disclosure_relation": "Canned: the company's relationship to Anthropic.",
            },
            "blocks": blocks,
            "history_paragraph": "Canned history paragraph.",
            "moat_narrative": "Canned moat narrative.",
            "management_narrative": "Canned management narrative.",
            "summary_paragraph": "Canned summary.",
            "assumptions_that_move": "Canned note on the assumptions that move the result.",
            "practice_questions": ["Canned question one?", "Canned question two?"],
            "glossary": [[t, "Canned definition."] for t in data["glossary_terms_available"]],
        }
        return text_turn(json.dumps(reply), usage)
