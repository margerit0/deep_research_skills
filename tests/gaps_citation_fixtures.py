"""Public synthetic S inputs: no user archive, provider or graph dependency."""

from copy import deepcopy
import hashlib


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _page(number, text, owner, title):
    return {"source_id": number, "url": f"https://sample.example.invalid/source-{number}",
            "title": title, "research_id": owner, "body_kind": "raw_content", "retrieval": "search",
            "source_trust": "third_party" if number in {12, 18} else "official",
            "body_sha256": _digest(text), "text_sha256": _digest(text), "start": 0,
            "end": len(text), "body_characters": len(text), "text": text, "truncated": False}


def gaps_sample(theme="tools", *, reverse=False, renumber=False):
    """Keep S's competing material shape, with independently generated prose.

    Historical counts and offsets are not execution outputs.  Each caller gets
    fresh records, and exact passages are assertions rather than selector input.
    """
    if theme not in {"tools", "venues"}:
        raise ValueError("unsupported synthetic topic")
    tools = theme == "tools"
    left, right = ("Orion", "Meridian") if tools else ("North Gallery", "River Museum")
    owner = "synthetic-gaps-" + theme
    subject = "subagent orchestration" if tools else "group reservation"
    nouns = ("native capability", "integration guide", "execution trigger", "selection advice") if tools else (
        "direct reservation", "visitor service guide", "reservation trigger", "visit advice")
    background = "Ordinary archive context has no additional claim about the requested comparison.\n"
    competitive = "Dispatch trigger routing and selection advice retain documented applicability conditions.\n"
    pages = []
    for number in range(1, 44):
        text = ((competitive if number <= 7 else background) * 170)[:11000]
        pages.append(_page(number, text, owner, f"{left} {right} background {number}"))
    header = "| Feature | Orion native | Meridian native | Applicable version |" if tools else (
        "| Group type | North Gallery direct | River Museum direct | Applicable notice |")
    rows = [f"| {subject} condition {number} | supported | not confirmed | current |" for number in range(1, 7)]
    table = "\n".join([header, "| --- | --- | --- | --- |", *rows])
    table_lead = f"The comparison table documents {subject} and {nouns[0]} for both requested objects.\n"
    table_body = background * 45 + table_lead + table + "\n" + background * 50
    pages[11] = _page(12, table_body, owner, f"{subject} comparison table")
    guide = (f"{right} {nouns[1]} describes connecting an external agent and inspecting subagent records. "
             "Inspecting records does not prove the workbench can create or execute native subagents.") if tools else (
        f"{right} {nouns[1]} describes an external booking desk and inspection of group reservation records. "
        "Inspecting records does not prove the museum directly confirms group reservations.")
    pages[13] = _page(14, background * 48 + guide + "\n" + background * 48, owner, nouns[1])
    terminology = f"The {subject} terminology distinguishes {nouns[0]} from externally provided service."
    pages[7] = _page(8, background * 42 + terminology + "\n" + background * 40, owner, f"{subject} terminology")
    limitation = f"The {subject} limitation applies only to the currently documented version; prior editions differ."
    pages[8] = _page(9, background * 44 + limitation + "\n" + background * 44, owner, f"{subject} limitations")
    exception = ("The execution trigger applies only to supported agents; unattended credential renewal is an exception.") if tools else (
        "The reservation trigger applies only to staffed hours; school-group admission is an exception.")
    pages[14] = _page(15, background * 62 + exception + "\n" + background * 30, owner, "Safety and applicability conditions")
    original = f"{right} {subject} follows the current native capability notice. The trigger must retain the current exception."
    pages[9] = _page(10, background * 20 + original + "\n" + background * 30, owner, "Current capability notice")
    old = deepcopy(pages[9])
    old["text"] = background * 20 + f"Prior edition permits unrestricted {subject}; the current notice withdraws that permission.\n" + background * 30
    old.update(body_sha256=_digest(old["text"]), text_sha256=_digest(old["text"]),
               body_characters=len(old["text"]), end=len(old["text"]))
    pages.append(old)
    clue = "The capability notice [10] needs its exact edition before selection advice can rely on the trigger."
    pages[17] = _page(18, (clue + "\n") * 105, owner, "Independent high-similarity commentary")
    mapping = {number: 18 - number if renumber else number for number in range(1, 18)}
    report = (f"# {left} and {right}\n\n{subject} comparison retains the native capability boundary. [{mapping[12]}][{mapping[14]}]\n\n"
              f"The {subject} terminology and current limitation must be read together. [{mapping[8]}][{mapping[9]}]\n\n"
              f"The execution trigger and safety condition remain version-bound. [{mapping[10]}][{mapping[15]}]\n\n"
              "Dispatch trigger routing and selection advice follow documented applicability conditions. [" + str(mapping[1]) + "]\n\n"
              "### Sources\n" + "\n".join(f"[{mapping[number]}] {pages[number-1]['title']}: {pages[number-1]['url']}" for number in range(1, 18)))
    revised = report.replace("Dispatch trigger routing and selection advice follow documented applicability conditions.",
                             "The documented trigger and selection advice retain the applicable exception.")
    issues = [
        {"category": "logic", "severity": "general", "problem": competitive.strip(),
         "suggestion": "Clarify dispatch trigger routing and selection advice.", "source_refs": [mapping[1], mapping[2]]},
        {"category": "quality", "severity": "general", "problem": competitive.strip(),
         "suggestion": "Preserve documented applicability conditions in the trigger.", "source_refs": [mapping[3], mapping[4]]},
        {"category": "citation", "severity": "suggestion", "problem": clue.replace("[10]", f"[{mapping[10]}]"),
         "suggestion": "Verify the exact edition; an independent similar webpage cannot replace it.", "source_refs": []},
        {"category": "quality", "severity": "suggestion", "problem": competitive.strip(),
         "suggestion": "Keep documented selection conditions.", "source_refs": [mapping[5], mapping[6], mapping[7]]},
    ]
    return {"sample": "S", "research_id": owner, "report": report, "revision_report": revised,
            "pages": list(reversed(pages)) if reverse else pages,
            "sources": [{"url": row["url"], "title": row["title"]} for row in pages[:43]],
            "light_issues": issues, "writer_ranges": [], "ambiguous_ref": mapping[10],
            "ref_numbers": mapping, "key_passages": {"table_header": header, "table_rows": rows,
                "guide": guide, "terminology": terminology, "limitation": limitation, "exception": exception},
            "differences": ["43 sources, 44 captures and 17 labels retain the historical shape; prose, lengths and offsets are synthetic.",
                            "Measured old selection gives key references 19 characters here, rather than the historical 1–2; the table and six rows are genuinely absent.",
                            "No selection coordinates or historical character totals are prefilled; old and new selectors execute against identical inputs."]}
