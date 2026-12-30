"""Write S's actual before/after source and transport receipts, offline only."""

import argparse
import ast
import json
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    # This must precede graph imports.  It clears inherited credentials,
    # rejects normal storage and blocks every non-fixture socket connection.
    from tests.offline_isolation import configure_environment, counters
    root = configure_environment()
    from pytest import MonkeyPatch
    from deep_research import source_evidence
    from deep_research.usage_accounting import receipt_usage
    from tests.gaps_citation_fixtures import gaps_sample
    from tests.stabilize_delivery_fixtures import material_state
    from tests.test_stabilize_report_actions import CountedModel, run_action, setup_report

    before_source = subprocess.run(["git", "show", "39db480:src/deep_research/source_evidence.py"], check=True,
                                   capture_output=True, text=True, encoding="utf-8").stdout
    names = {"_light_source_references", "_light_passages", "light_evidence_payload"}
    namespace = dict(vars(source_evidence))
    functions = [node for node in ast.parse(before_source).body if isinstance(node, ast.FunctionDef) and node.name in names]
    exec(compile(ast.Module(body=functions, type_ignores=[]), "pre-gaps-material-selector", "exec"), namespace)

    def describe(fixture, payload):
        text = "\n".join(row["text"] for row in payload["sources"])
        passages = fixture["key_passages"]
        references = payload["source_refs"]
        per_reference = {}
        for number in (8, 9, 10, 12, 14, 15):
            reference = references.get(str(number))
            per_reference[str(number)] = sum(len(row["text"]) for row in payload["sources"]
                if reference and all(row.get(key) == reference[key] for key in ("url", "body_sha256"))) if reference else None
        return {"source_text_characters": sum(len(row["text"]) for row in payload["sources"]),
                "snapshots_shown": len({(row["url"], row["body_sha256"]) for row in payload["sources"]}),
                "per_reference_characters": per_reference,
                "tiny_unique_references": sum(sum(len(row["text"]) for row in payload["sources"]
                    if all(row.get(key) == reference[key] for key in ("url", "body_sha256"))) <= 2
                    for reference in references.values()),
                "table_header_visible": passages["table_header"] in text,
                "six_rows_visible": [row in text for row in passages["table_rows"]],
                "conditions_visible": {key: passages[key] in text for key in ("guide", "terminology", "limitation", "exception")},
                "textual_reference_issue": payload.get("issue_material", [None, None, None])[2],
                "material_visibility": payload.get("reference_material", [])}

    results = []
    for theme in ("tools", "venues"):
        fixture = gaps_sample(theme)
        old = namespace["light_evidence_payload"](material_state(fixture), fixture["revision_report"],
                                                  issues=fixture["light_issues"])
        with MonkeyPatch.context() as patch:
            directory = root / theme
            directory.mkdir()
            setup = setup_report.__wrapped__(directory, patch)
            fixture, state, record, _ = setup.make(fixture_data=fixture)
            parent, attempt = setup.command(record, state)
            important = {"category": "fact", "severity": "important",
                         "problem": "The unchanged table still has a material current-version conflict.",
                         "suggestion": "Preserve the current capability boundary.", "source_refs": [12]}
            model = CountedModel(fixture["revision_report"], [important])
            result = run_action(setup, state, parent, attempt, model, patch)
            writer_input = model.inputs[0][-1].content
            writing = json.loads(writer_input.split("\n\n同版材料：\n", 1)[1])
            review = json.loads(model.inputs[1][-1].content)
            recheck = {"sources": review["same_version_material"], "source_refs": review["source_refs"],
                       "issue_material": result["report_reviews"][-1]["_light_material"]["issue_material"],
                       "reference_material": result["report_reviews"][-1]["_light_material"]["reference_material"]}
            old_receipt, write_receipt, review_receipt = [describe(fixture, item) for item in (old, writing, recheck)]
            assert not old_receipt["table_header_visible"] and not all(old_receipt["six_rows_visible"])
            for item in (write_receipt, review_receipt):
                assert item["table_header_visible"] and all(item["six_rows_visible"]) and all(item["conditions_visible"].values())
                assert item["source_text_characters"] <= 48000
                assert item["textual_reference_issue"]["status"] == "unlocated"
            usage = receipt_usage(setup.journal, "thread", state["active_research_id"], attempt["run_id"])["run_totals"]
            assert model.calls == ["write", "review"] and usage["model_requests"] == 2 and usage["search_requests"] == 0
            assert result["report_selection"]["preferred_report_sha256"] == source_evidence._text_digest(fixture["report"])
            results.append({"theme": theme, "synthetic": True, "sources": 43, "captures": 44, "labels": 17,
                            "baseline": "39db480", "before": old_receipt, "actual_revision": write_receipt,
                            "actual_recheck": review_receipt, "model_calls": model.calls,
                            "model_requests": usage["model_requests"], "search_requests": usage["search_requests"],
                            "default_parent_retained": True,
                            "report_sha256": source_evidence._text_digest(review["report"]),
                            "material_limits": result["report_reviews"][-1]["report_review_summary"]["material_limits"],
                            "differences": fixture["differences"]})
    boundary = counters()
    assert boundary["blocked_connections"] == boundary["blocked_storage_attempts"] == boundary["real_external_requests"] == 0
    output = json.dumps({"version": 1, "synthetic": True, "historical_numbers_are_not_execution_results": True,
                         "results": results, "isolation": boundary}, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output, encoding="utf-8")
        print(f"Wrote offline source receipts: {args.output}")
    else:
        print(output)


if __name__ == "__main__":
    main()
