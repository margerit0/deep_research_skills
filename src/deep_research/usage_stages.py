"""Pure reporting categories; classification never changes budget accounting."""


def detailed_stage(row):
    operation, phase, node = row.get("operation", ""), row.get("phase", ""), row.get("node_id", "")
    if operation == "report_review":
        return "review"
    if row.get("kind") == "search" or operation == "search":
        return "search"
    if row.get("kind") == "summary" or operation == "page_summary":
        return "summary"
    if phase == "scoping":
        return "scoping"
    if phase == "brief":
        return "brief"
    if phase == "compression" or "compress" in operation or "compress" in node:
        return "compression"
    if phase == "supervisor" or operation == "supervisor_decision":
        return "supervisor"
    if phase == "verification":
        return "review"
    if phase in {"writing", "revision"}:
        return "writing"
    return "researcher"


def acceptance_stage(row):
    if row.get("phase") == "revision":
        return "revision"
    if row.get("phase") in {"scoping", "brief"}:
        return "pre_research"
    stage = detailed_stage(row)
    return stage if stage in {"writing", "review"} else "research"
