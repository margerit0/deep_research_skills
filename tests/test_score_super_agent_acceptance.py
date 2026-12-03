"""Check PEP 779 support using the excerpts saved with the public claim."""

import json

import pytest

from deep_research.report_review import report_claims, source_span
from scripts.score_super_agent_acceptance import FIXTURE, _content_score, _digest

SAMPLE = json.loads(FIXTURE.read_bytes())
PROPOSED = (
    "Specific criteria for making free-threaded Python officially supported (phase II), as we propose them:\n"
    "We believe Python 3.14 is the right time frame for phase II of "
    "[PEP 703](../pep-0703/ \"Making the Global Interpreter Lock Optional in CPython\")."
)
METADATA = "Status:\n:   Final\n\nPython-Version:\n:   3.14"
ACCEPTED = "The Steering Council accepts PEP 779 with requirements to be addressed during phase II."
MEANING = "Phase II would make the free-threaded build officially supported but still optional."


@pytest.mark.parametrize(
    "excerpts,split_source,expected",
    [
        ([PROPOSED], False, 0),
        ([MEANING], False, 0),
        ([METADATA, MEANING], False, 0),
        ([ACCEPTED, MEANING], False, 0),
        ([METADATA, ACCEPTED, PROPOSED], False, 0),
        ([METADATA, ACCEPTED, MEANING], True, 0),
        ([METADATA, ACCEPTED, MEANING], False, 1),
    ],
)
def test_b_requires_evidence_of_accepted_phase_and_its_meaning(excerpts, split_source, expected):
    def source(url, body):
        return {"url": url, "text": body, "start": 0, "body_sha256": _digest(body)}

    a = source(SAMPLE["sources"]["A"]["url"], SAMPLE["sources"]["A"]["text"])
    b_url = SAMPLE["sources"]["B"]["url"]
    b = source(b_url, "\n\n".join((METADATA, ACCEPTED, MEANING, PROPOSED)))
    other_b = source(b_url, ACCEPTED)
    evidence = []
    for excerpt in excerpts:
        page = other_b if split_source and excerpt == ACCEPTED else b
        evidence.append(source_span(page, page["text"].index(excerpt), excerpt))

    report = "。".join(SAMPLE["claims"][key] for key in ("condition", "userB", "publicB")) + "。"
    a_claim, private, b_claim = report_claims(report)
    support = [
        {
            "claim_id": 1,
            "claim_sha256": _digest(a_claim["text"]),
            "evidence": [source_span(a, 0, a["text"])],
        },
        {
            "claim_id": 2,
            "claim_sha256": _digest(private["text"]),
            "evidence": [],
            "task_replies": [
                {"turn_id": "reply-b", "task_id": "task-b", "text_sha256": _digest(SAMPLE["answer"])}
            ],
        },
        {"claim_id": 3, "claim_sha256": _digest(b_claim["text"]), "evidence": evidence},
    ]
    state = {
        "final_report": report,
        "source_evidence": [a, b, other_b],
        "report_reviews": [{"passed": True, "report_sha256": _digest(report), "source_support": support}],
    }
    score = _content_score(
        state,
        {"reply-b": {"body": {"text": SAMPLE["answer"], "task_id": "task-b"}}},
        {"task-b": "B"},
        SAMPLE,
    )
    assert score["score"] == expected
    assert score["content_errors"] == ([] if expected else ["B_missing_official_support_or_optionality"])
