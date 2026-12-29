"""Synthetic raw review decisions for the two historical failure shapes.

No historical report, URL, credential, database or paid endpoint is required.
The same fixture can run against the untouched c354bb6 source tree.
"""

import json
import re
from collections import Counter

from langchain_core.messages import AIMessage

URL = "https://example.org/revision-fixture?version=1"
AUTHOR_NOTE = "以下为基于上述证据的推断，不是来源直接结论。"


def tagged(content, tag):
    return json.loads(content.split("<" + tag + ">")[1].split("</" + tag + ">")[0])


def fixture(count=35, *, author=False):
    from deep_research.source_evidence import capture_source_evidence, record_source_evidence
    sentences = [f"对象{i}的结论保留其限定 [1]。" for i in range(1, count + 1)]
    if author:
        sentences[25] = AUTHOR_NOTE
    report = "\n\n".join(sentences) + "\n\n### 来源\n[1] " + URL
    with capture_source_evidence() as records:
        record_source_evidence(URL, {"raw_content": "\n".join(sentences)})
    return {"sources": [{"url": URL}], "source_evidence": records,
            "active_research_id": "synthetic-research", "active_turn_id": "synthetic-turn"}, report


def r1_rows(prefix="", *, relation=None):
    first = prefix + "claim 27 推荐了预览功能，claim 8 也谈到其状态。"
    rows = [(27, first), (11, "断言 11 漏掉范围限定。"), (14, "断言 14 漏掉操作前提。"),
            (16, "断言 16 遗漏模式例外。"), (24, "断言 24 的条件过宽。")]
    relations = {27: relation} if relation else {}
    return rows, relations


def r2_rows(*, improved=False, variant="joint"):
    pending = [*range(1, 17), 18, 59, 68, 80]
    if improved:
        pending.remove(1)
        pending.remove(2)
    rows = []
    for number in pending:
        if number in {15, 59}:
            reason = f"断言 {number} 与断言 {59 if number == 15 else 15} 的额度结论矛盾，二者都遗漏例外。"
        elif number in {18, 68, 80}:
            reason = f"断言 {number}：断言 18、68、80 对同一配对限制存在矛盾。"
        else:
            reason = f"断言 {number} 遗漏实质条件。"
        rows.append((number, reason))
    relations = {}
    if variant == "read_only":
        rows = [(number, text) for number, text in rows if number != 68]
        for number in (18, 80):
            relations[number] = {"target_ids": [18, 80], "context_ids": [68], "location": "joint", "type": "contradiction"}
    elif variant == "uncertain":
        relations[80] = {"target_ids": [80], "context_ids": [], "location": "uncertain", "type": "contradiction"}
    globals_ = ["整稿一致性问题甲。", "整稿一致性问题乙。"]
    if improved:
        globals_.append("整稿一致性问题丙。")
    return rows, relations, globals_


class RawReviewer:
    """Select a fixed response by actual operation and claim content, never by call order."""

    def __init__(self, rows=(), relations=None, globals_=(), *, excerpt_issues=None):
        self.rows = list(rows)
        self.relations = relations or {}
        self.globals = list(globals_)
        self.calls = Counter()
        self.inputs = []
        self.excerpt_issues = excerpt_issues or {}

    async def ainvoke(self, messages):
        content = messages[-1].content
        self.inputs.append(content)
        if "<Conditions to check>" in content:
            self.calls["omission_scan"] += 1
            answer = {"omissions": [], "premise_issues": []}
        elif "<Verified sources>" in content:
            self.calls["consistency_review"] += 1
            answer = {"passed": not self.globals, "issues": self.globals, "issue_claim_ids": [0] * len(self.globals),
                      "condition_coverage": [{"condition_id": 1, "claim_ids": [1]}]}
        elif "<Claim source excerpts>" in content:
            self.calls["excerpt_review"] += 1
            rows = tagged(content, "Claim source excerpts")
            answer = {"checks": [{"claim_id": row["claim_id"], "issue": self.excerpt_issues.get(row["claim_id"], ""),
                                   **({"support_kind": row["support_kind"]} if "support_kind" in row else {})}
                                  for row in rows]}
        elif "<Claims to check>" in content:
            self.calls["claim_review"] += 1
            claims = tagged(content, "Claims to check")
            ids = {row["claim_id"] for row in claims}
            issues, positions, relationships = [], [], []
            for number, text in self.rows:
                if number not in ids:
                    continue
                index = len(issues)
                issues.append(text)
                positions.append(number)
                if number in self.relations:
                    relationships.append({"issue_index": index, **self.relations[number]})
            if 1 in ids:
                issues.extend(self.globals)
                positions.extend([0] * len(self.globals))
            source = re.findall(r"^Source (\d+): (.+)$", content, re.M)
            if len(source) != 1:
                raise AssertionError("Undefined source layout in fixed fixture")
            source_id, metadata = int(source[0][0]), json.loads(source[0][1])
            support = []
            for row in claims:
                if row["text"] == AUTHOR_NOTE:
                    support.append({"claim_id": row["claim_id"], "support_kind": "report_presentation", "evidence": []})
                else:
                    support.append({"claim_id": row["claim_id"], "evidence": [{"source_id": source_id,
                                    "start_line": 1, "end_line": metadata["visible_line_count"]}]})
            answer = {"passed": not issues, "issues": issues, "issue_claim_ids": positions, "support": support}
            if "本次只核验本批" not in messages[0].content:
                answer["condition_coverage"] = [{"condition_id": 1, "claim_ids": [min(ids)]}]
            if relationships:
                answer["issue_relations"] = relationships
        elif "<Indexed source evidence>" in content and "<Candidate report>" not in content:
            self.calls["source_selection"] += 1
            answer = {"prerequisites": [], "prerequisites_absent_reason": "该虚构材料没有其他实质适用前提。",
                      "conditions": [{"condition": "结论须保留相应限定。", "source": {"source_id": 1, "start_line": 1, "end_line": 1}}]}
        else:
            raise AssertionError("Undefined model operation in fixed fixture")
        return AIMessage(content=json.dumps(answer, ensure_ascii=False), response_metadata={"finish_reason": "stop"})


def r1_groups(claims, labels, sources, supplemental_ids, **kwargs):
    """Preserve the historical raw [27, 11] pair inside one real bounded batch."""
    first = [11, 14, 16, 24, 27, 30, 31]
    ordered = [*first, *(row["claim_id"] for row in claims if row["claim_id"] not in first)]
    by_id = {row["claim_id"]: row for row in claims}
    return [([by_id[number] for number in ordered[start:start + 7]], {1}) for start in range(0, len(ordered), 7)]


if __name__ == "__main__":
    import argparse
    import asyncio
    import sys

    parser = argparse.ArgumentParser()
    parser.add_argument("--source", help="Run the identical fixture against another unchanged src directory")
    args = parser.parse_args()
    if args.source:
        sys.path.insert(0, args.source)
    from deep_research import report_review
    from deep_research.report_repair import plan_claim_revision

    output = []
    original_batches = report_review.plan_batches
    for name in ("R1", "R2"):
        if name == "R1":
            state, report = fixture(author=True)
            rows, relations = r1_rows()
            globals_ = []
            report_review.plan_batches = r1_groups
        else:
            state, report = fixture(86)
            rows, relations, globals_ = r2_rows()
            report_review.plan_batches = original_batches
        model = RawReviewer(rows, relations, globals_)
        result = asyncio.run(report_review.review_report(model, state, report))
        saved = report_review.review_record(report, "synthetic-writer", {"status": "completed", **result})
        plan = plan_claim_revision(state, report, saved)
        summary = result.get("verification_summary", {})
        output.append({"case": name, "model_requests": sum(model.calls.values()), "operations": dict(model.calls),
                       "verified": len(summary.get("verified_ids", [])), "pending": len(summary.get("pending_ids", [])),
                       "legacy_details": len(result["issues"]), "local_targets": list(plan.spans) if plan else [],
                       "full_issue_set": bool(result.get("issue_set")), "passed": result["passed"], "search_requests": 0})
    print(json.dumps(output, ensure_ascii=False))
