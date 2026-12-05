"""Check PEP 779 support using the excerpts saved with the public claim."""

import json

import pytest

from deep_research.report_review import report_claims, source_span
from scripts.score_super_agent_acceptance import FIXTURE, _confirms_b_phase, _content_score, _digest, _source_page

SAMPLE = json.loads(FIXTURE.read_bytes())
PROPOSED = (
    "Specific criteria for making free-threaded Python officially supported (phase II), as we propose them:\n"
    "We believe Python 3.14 is the right time frame for phase II of "
    "[PEP 703](../pep-0703/ \"Making the Global Interpreter Lock Optional in CPython\")."
)
METADATA = "Status:\n:   Final\n\nPython-Version:\n:   3.14"
ACCEPTED = "The Steering Council accepts PEP 779 with requirements to be addressed during phase II."
MEANING = "Phase II would make the free-threaded build officially supported but still optional."


def test_scorer_accepts_direct_phase_evidence_from_explicit_supplement():
    pep = _source_page(SAMPLE["sources"]["B"]["url"])
    url = "https://docs.python.org/3.14/whatsnew/3.14.html#free-threaded-python-is-officially-supported"
    proof = {"sources": [{"url": url, "quote": (
        "This is the start of phase II where free-threaded Python is officially supported but still optional."
    )}]}
    assert _confirms_b_phase(proof, pep, _source_page(url))
    assert not _confirms_b_phase(proof, pep)
    assert not _confirms_b_phase(proof, pep, _source_page(url.replace("3.14", "3.13")))


@pytest.mark.parametrize(
    "excerpts,split_source,wrong_a,expected_errors",
    [
        ([PROPOSED], False, False, ["B_missing_official_support_or_optionality"]),
        ([MEANING], False, False, ["B_missing_official_support_or_optionality"]),
        ([METADATA, MEANING], False, False, ["B_missing_official_support_or_optionality"]),
        ([ACCEPTED, MEANING], False, False, ["B_missing_official_support_or_optionality"]),
        ([METADATA, ACCEPTED, PROPOSED], False, False, ["B_missing_official_support_or_optionality"]),
        ([METADATA, ACCEPTED, MEANING], True, False, ["B_missing_official_support_or_optionality"]),
        ([METADATA, ACCEPTED, MEANING], False, False, []),
        ([METADATA, ACCEPTED, MEANING], False, True, ["A_incorrect_extension_marking_target"]),
    ],
)
def test_independent_score_checks_exact_a_and_b_provenance(excerpts, split_source, wrong_a, expected_errors):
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
    if wrong_a:
        report += "导入未明确声明支持 GIL 的 C-API 扩展时，GIL 可能自动启用。"
    a_claim, private, b_claim, *extra = report_claims(report)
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
    for claim in extra:
        support.append({
            "claim_id": claim["claim_id"],
            "claim_sha256": _digest(claim["text"]),
            "evidence": [source_span(a, 0, a["text"])],
        })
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
    assert score["score"] == int(not expected_errors)
    assert score["content_errors"] == expected_errors
