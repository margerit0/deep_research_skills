"""Score the fixed CPython A/B workbench acceptance from a provider run directory."""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

from deep_research.report_review import report_claims, source_excerpt

FIXTURE = (
    Path(__file__).resolve().parents[1] / "tests/fixtures/super-agent-acceptance.json"
)


def _load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _tasks(snapshot):
    receipts = snapshot.get("receipts") or {}
    if not receipts:
        return []
    return list(receipts.values())[-1].get("tasks") or []


def _source_page(url):
    parsed = urlsplit(url)
    return parsed.hostname, parsed.path.rstrip("/")


def _supports_from(proof, page, *phrases):
    return any(
        _source_page(anchor["url"]) == page
        and all(phrase in anchor["quote"].lower() for phrase in phrases)
        for anchor in proof["sources"]
    )


def _confirms_b_phase(proof, page, supplement=None):
    if supplement and _supports_from(
        proof, supplement, "the start of phase ii", "officially supported but still optional",
    ):
        return True
    # This scorer checks the fixed PEP 779 case. Use only visible proof from one
    # revision of that page, including its decision, version, and phase meaning.
    quotes_by_body = {}
    for anchor in proof["sources"]:
        if _source_page(anchor["url"]) == page:
            quotes_by_body.setdefault(anchor["body_sha256"], []).append(anchor["quote"])
    required = (
        r"^[ \t]*Status:\s*:?\s*Final[ \t]*$",
        r"^[ \t]*Python-Version:\s*:?\s*3\.14[ \t]*$",
        r"\bThe Steering Council accepts PEP 779\b",
        r"\bPhase II\s+would make the free-threaded build\s+officially supported but still optional\b",
    )
    return any(
        all(
            any(re.search(pattern, quote, re.IGNORECASE | re.MULTILINE) for quote in quotes)
            for pattern in required
        )
        for quotes in quotes_by_body.values()
    )


def _content_score(state, posts, labels, sample):
    report = state.get("final_report")
    reviews = state.get("report_reviews") or []
    rejected = [
        item
        for item in reviews
        if item.get("status") == "completed" and item.get("passed") is False
    ]
    review = next(
        (
            item
            for item in reversed(reviews)
            if item.get("passed")
            and report
            and item.get("report_sha256") == _digest(report)
        ),
        None,
    )
    errors = []
    proofs = []
    if review:
        claims = {item["claim_id"]: item["text"] for item in report_claims(report)}
        supports = review.get("source_support", [])
        if sorted(item["claim_id"] for item in supports) != list(claims):
            errors.append("incomplete_or_duplicate_claim_coverage")
        for item in supports:
            claim = claims.get(item["claim_id"], "")
            if item.get("claim_sha256") != _digest(claim):
                errors.append(f"claim_hash_mismatch:{item['claim_id']}")
                continue
            anchors = []
            for anchor in item.get("evidence", []):
                try:
                    quote = source_excerpt(
                        anchor, {"sources": state.get("source_evidence", [])}
                    )
                    anchors.append({**anchor, "quote": quote})
                except ValueError:
                    errors.append(f"unresolved_source_anchor:{item['claim_id']}")
            replies = []
            for anchor in item.get("task_replies", []):
                post = posts.get(anchor["turn_id"], {})
                body = post.get("body", {})
                if (
                    body.get("task_id") == anchor["task_id"]
                    and _digest(body.get("text", "")) == anchor["text_sha256"]
                ):
                    replies.append(
                        {
                            "turn_id": anchor["turn_id"],
                            "task": labels.get(anchor["task_id"]),
                        }
                    )
                else:
                    errors.append(f"unresolved_user_reply:{item['claim_id']}")
            if not (anchors or replies):
                errors.append(f"no_provenance:{item['claim_id']}")
            proofs.append({"claim": claim, "sources": anchors, "task_replies": replies})

        a = _source_page(sample["sources"]["A"]["url"])
        b = _source_page(sample["sources"]["B"]["url"])
        swapped_a_target = any(
            _supports_from(p, a, "not explicitly marked")
            and re.search(
                r"(?:未|没有).{0,12}(?:声明|标[明记注])\s*(?:为\s*)?支持\s*(?:GIL\b|全局解释器锁)",
                p["claim"],
                re.I,
            )
            for p in proofs
        )
        if swapped_a_target:
            errors.append("A_incorrect_extension_marking_target")
        if not any(
            "C-API" in p["claim"]
            and "GIL" in p["claim"]
            and "可能" in p["claim"]
            and re.search(
                r"(?:未|没有).{0,12}(?:声明|标[明记注]).{0,18}(?:自由线程|free[- ]thread(?:ing|ed)|无\s*GIL)",
                p["claim"],
                re.I,
            )
            and _supports_from(
                p,
                a,
                "may",
                "automatically be enabled",
                "c-api extension",
                "not explicitly marked",
            )
            for p in proofs
        ):
            errors.append("A_missing_trigger_or_possibility")
        supplement_url = sample["sources"]["B"].get("supplement_url")
        supplement = _source_page(supplement_url) if supplement_url else None
        if not any(
            re.search("正式(受|获得)?支持", p["claim"])
            and "可选" in p["claim"]
            and _confirms_b_phase(p, b, supplement)
            for p in proofs
        ):
            errors.append("B_missing_official_support_or_optionality")
        if not any(
            "3.14" in p["claim"]
            and "用户" in p["claim"]
            and not p["sources"]
            and any(
                r["task"] == "B"
                and posts[r["turn_id"]]["body"]["text"] == sample["answer"]
                for r in p["task_replies"]
            )
            for p in proofs
        ):
            errors.append("B_missing_private_reply_attribution")

    missing = (["report"] if not report else []) + (
        ["approved_review"] if not review else []
    )
    review_failed = bool(rejected) or bool(errors)
    return {
        "score": (0 if review_failed else None) if missing else int(not errors),
        "comment": "missing_feedback" if missing else "failed" if errors else "passed",
        "missing_feedback": missing,
        "first_content_error": rejected[0].get("issues") if rejected else None,
        "content_errors": errors,
        "evaluator_errors": [
            r.get("diagnostics") for r in reviews if r.get("status") != "completed"
        ],
        "proofs": proofs,
    }


def score(directory, sample):
    """Score delivery and content independently, including incomplete runs."""

    def snapshot(name):
        path = directory / f"{name}.json"
        return _load(path) if path.is_file() else {}

    attempt = _load(directory / "attempt.json")
    plan = _load(directory / "plan.json")
    first, after, final = (
        snapshot(name) for name in ("01-before-restart", "03-after-restart", "04-final")
    )
    latest = final or snapshot("99-first-failure") or after or first
    labels = {}
    initial_tasks = _tasks(first)
    if len(initial_tasks) == 2:
        public = [
            t for t in initial_tasks if "3.13" in t["topic"] and "GIL" in t["topic"]
        ]
        if len(public) == 1:
            labels = {t["id"]: "A" if t == public[0] else "B" for t in initial_tasks}
    posts = {item["id"]: item for item in attempt.get("posts", [])}
    ledger_path = directory / "calls.jsonl"
    ledger = (
        [
            json.loads(line)
            for line in ledger_path.read_text(encoding="utf-8").splitlines()
        ]
        if ledger_path.is_file()
        else []
    )
    starts = [row for row in ledger if row["event"] == "start"]
    gateway = [
        row
        for row in ledger
        if row["event"] == "finish"
        and row["kind"] in {"model", "tavily"}
        and (row.get("error") or (row.get("status") or 0) >= 400)
    ]
    indexed = {(row["kind"], row["number"]): row for row in starts}
    gateway = [
        {**row, "purpose": indexed.get((row["kind"], row["number"]), {}).get("purpose")}
        for row in gateway
    ]
    counts = Counter(
        (row["phase"], labels.get(row.get("task_id"), "unassigned"), row["kind"])
        for row in starts
    )
    totals = Counter(row["kind"] for row in starts)
    limits = {
        k: plan["budget"][v]
        for k, v in (
            ("model", "modelHttp"),
            ("tavily", "tavilyHttp"),
            ("source_http", "sourceHttp"),
            ("worker", "workerInvocations"),
        )
    }
    state = latest.get("state", {}).get("values", {})
    phases = {
        name: {labels.get(t["id"], t["id"]): t["status"] for t in _tasks(snap)}
        for name, snap in (("before", first), ("restart", after), ("final", final))
    }
    stopped = snapshot("02-stopped-counts")
    restarted = snapshot("03-after-restart-counts")
    reloaded = snapshot("03-after-reload-counts")
    bodies = [item["body"] for item in posts.values()]
    same_input = (
        plan.get("prompt") == sample["prompt"]
        and plan.get("answer") == sample["answer"]
        and bool(bodies)
        and bodies[0].get("text") == sample["prompt"]
    )
    targeted = (
        len(bodies) == 2
        and bodies[-1].get("text") == sample["answer"]
        and labels.get(bodies[-1].get("task_id")) == "B"
    )
    checks = {
        "fixed_input": same_input,
        "A_finished_B_waited": phases["before"]
        == {"A": "completed", "B": "awaiting_input"},
        "restart_preserved_tasks": bool(initial_tasks)
        and initial_tasks == _tasks(after),
        "no_calls_during_restart": bool(stopped) and stopped == restarted,
        "no_calls_during_reload": restarted == reloaded if reloaded else None,
        "answer_targeted_B": targeted,
        "both_completed": phases["final"] == {"A": "completed", "B": "completed"}
        and state.get("research_status") == "succeeded"
        and state.get("research_phase") == "complete",
        "worker_and_search_counts": tuple(
            counts[k]
            for k in (
                ("before", "A", "worker"),
                ("before", "A", "tavily"),
                ("before", "B", "worker"),
                ("before", "B", "tavily"),
                ("after", "A", "worker"),
                ("after", "A", "tavily"),
                ("after", "B", "worker"),
                ("after", "B", "tavily"),
            )
        )
        == (1, 1, 1, 0, 0, 0, 1, 1)
        and totals["worker"] == 3
        and totals["tavily"] == 2,
        "within_provider_budget": not any(row["event"] == "denied" for row in ledger)
        and all(totals[k] <= value for k, value in limits.items()),
    }
    return {
        "commit": plan["commit"],
        "research_id": latest.get("id", {}).get("research"),
        "research_status": state.get("research_status"),
        "research_phase": state.get("research_phase"),
        "execution": {
            "score": int(all(checks.values())),
            "checks": checks,
            "task_states": phases,
            "comment": attempt.get("error") or "workbench delivery checked",
            "first_execution_failure": attempt.get("error")
            or next(iter(state.get("research_errors") or []), None),
        },
        "calls": {
            "by_phase_task_and_kind": {
                "/".join(key): value for key, value in counts.items()
            },
            "totals": {k: totals[k] for k in limits},
            "limits": limits,
            "model_attempts_by_purpose": dict(
                Counter(
                    row.get("purpose", "unclassified")
                    for row in starts
                    if row["kind"] == "model"
                )
            ),
            "gateway_failures": gateway,
            "summary_outcomes": dict(
                Counter(
                    row["status"] for row in ledger if row["event"] == "summary_result"
                )
            ),
            "tasks_before_restart": [
                {
                    "label": labels.get(t["id"]),
                    "status": t["status"],
                    "question": t.get("question"),
                }
                for t in initial_tasks
            ],
        },
        "content": _content_score(state, posts, labels, sample),
    }


def main():
    """Write a new score file and exit nonzero unless both checks pass."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = score(args.directory, _load(FIXTURE))
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
        file.write("\n")
    return 0 if result["execution"]["score"] == result["content"]["score"] == 1 else 1


if __name__ == "__main__":
    raise SystemExit(main())
