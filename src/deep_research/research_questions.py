"""Question ownership for new proposals, independent of display groups and tasks.

The existing scoping decision extracts questions. This module only checks
references and freezes the user's selection; it never splits prose or calls a model.
"""

from copy import deepcopy
import hashlib
import json
import re
from typing import Literal

from pydantic import Field, model_validator

from deep_research.scoping_contract import Direction, Id, Strict, Text, unique


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


class QuestionCondition(Strict):
    text: Text
    object_ids: list[Id] = Field(default_factory=list, max_length=16)


class ProposedQuestion(Strict):
    id: Id
    text: Text
    requirement_index: int = Field(ge=0, description="Index in the original requirements supplied with this decision.")
    user_requirement: Text = Field(description="Verbatim excerpt of that original requirement, preserving this question's purpose.")
    object_ids: list[Id] = Field(max_length=16, description="Only applicable selected candidate IDs, not object slots or display groups.")
    conditions: list[QuestionCondition] = Field(default_factory=list, max_length=32)
    group: Text | None = None
    title: Text | None = None
    checked: bool = True
    origin: Literal["explicit", "recommended", "optional"] | None = Field(default=None,
        description="explicit: user-stated question; recommended: core suggestion; optional: unchecked extension. Suggestions quote the broad request without claiming its details were user-stated.")

    @model_validator(mode="after")
    def distinct(self):
        unique(self.object_ids)
        for condition in self.conditions:
            unique(condition.object_ids)
            if not set(condition.object_ids) <= set(self.object_ids):
                raise ValueError("Invalid question objects")
        return self


def check_questions(questions, objects, requirements):
    """Check verifiable provenance, without claiming to prove semantic coverage."""
    unique(question.id for question in questions)
    selected = {obj.selected for obj in objects if obj.selected}
    modern = any(question.origin is not None for question in questions)
    if modern and any(question.origin is None for question in questions):
        raise ValueError("Missing question origin")
    if modern:
        unique(re.sub(r"[\s，,。.!！?？]+", "", question.text).casefold() for question in questions)
    for question in questions:
        if (question.requirement_index >= len(requirements)
                or question.user_requirement not in requirements[question.requirement_index]):
            raise ValueError("Invalid question requirement")
        if not set(question.object_ids) <= selected:
            raise ValueError("Invalid question objects")
        if selected and not question.object_ids:
            raise ValueError("Missing question objects")
        if modern:
            if question.origin == "optional" and question.checked:
                raise ValueError("Optional extension must default unchecked")
            if any(condition.text not in requirements[question.requirement_index] for condition in question.conditions):
                raise ValueError("Unstated necessary condition")
    return questions


def _meaning(question):
    return {"text": question.text, "requirement_index": question.requirement_index,
            "user_requirement": question.user_requirement,
            "object_ids": sorted(question.object_ids),
            "conditions": sorted([{"text": item.text, "object_ids": sorted(item.object_ids)}
                                  for item in question.conditions], key=canonical)}


def question_map(decision, research_id, turn_id, requirements):
    check_questions(decision.questions, decision.objects, requirements)
    modern = any(question.origin is not None for question in decision.questions)
    questions, directions = [], []
    for question in decision.questions:
        meaning = _meaning(question)
        identity = "question-" + sha256([research_id, meaning])[:20]
        title = question.title or question.text
        if modern:
            title = "；".join([title, *(item.text for item in question.conditions if item.text not in title)])
        questions.append({"id": identity, **meaning, "selection_id": identity,
                          "group": question.group, "title": title,
                          **({"origin": question.origin, "default_checked": question.checked} if modern else {})})
        directions.append(Direction(id=identity, title=title, checked=question.checked))
    unique(row["id"] for row in questions)
    unique(row.title for row in directions)
    return {"version": 2 if modern else 1, "research_id": research_id, "proposal_turn_id": turn_id,
            **({"model_questions": [question.model_dump(exclude_none=True) for question in decision.questions]} if modern else {}),
            "requirements": list(requirements), "questions": questions,
            "selection_ids": [row.id for row in directions]}, directions


def validate_question_map(mapping, proposal):
    if (not isinstance(mapping, dict) or type(mapping.get("version")) is not int or mapping["version"] not in {1, 2}
            or mapping.get("research_id") != proposal.research_id
            or mapping.get("proposal_turn_id") != proposal.proposal_turn_id
            or mapping.get("selection_ids") != [d.id for d in proposal.directions]):
        raise ValueError("Question proposal changed")
    requirements = mapping.get("requirements")
    if not isinstance(requirements, list) or any(not isinstance(text, str) for text in requirements):
        raise ValueError("Invalid question requirement")
    rows = mapping.get("questions")
    if not isinstance(rows, list) or len(rows) != len(proposal.directions):
        raise ValueError("Question proposal changed")
    if mapping["version"] == 2:
        originals = mapping.get("model_questions")
        if not isinstance(originals, list) or len(originals) != len(rows):
            raise ValueError("Question provenance unavailable")
        originals = [ProposedQuestion.model_validate(item) for item in originals]
        check_questions(originals, proposal.objects, requirements)
        for original, row in zip(originals, rows):
            if (row.get("id") != "question-" + sha256([proposal.research_id, _meaning(original)])[:20]
                    or row.get("origin") != original.origin or row.get("default_checked") != original.checked):
                raise ValueError("Question provenance changed")
    parsed = []
    for row, direction in zip(rows, proposal.directions):
        if not isinstance(row, dict) or row.get("selection_id") != direction.id or row.get("title") != direction.title:
            raise ValueError("Question proposal changed")
        data = {key: row[key] for key in (
            "id", "text", "requirement_index", "user_requirement", "object_ids", "conditions", "group", "title")}
        if mapping["version"] == 2:
            if type(row.get("default_checked")) is not bool or row.get("origin") is None:
                raise ValueError("Invalid question origin")
            data.update(origin=row["origin"], checked=row["default_checked"])
        question = ProposedQuestion.model_validate(data)
        if question.id != "question-" + sha256([proposal.research_id, _meaning(question)])[:20]:
            raise ValueError("Question proposal changed")
        parsed.append(question)
    check_questions(parsed, proposal.objects, requirements)
    return deepcopy(rows)


def confirmed_questions(proposal, mapping):
    rows = validate_question_map(mapping, proposal)
    fixed = proposal.confirmed_scope
    if not fixed:
        raise ValueError("Confirmation required")
    selected = {obj.id for obj in fixed.objects}
    if mapping["version"] == 2:
        selection = proposal.draft
        if (selection is None or selection.objects != {obj.slot: obj.id for obj in fixed.objects}
                or not set(selection.direction_ids) <= set(mapping["selection_ids"])
                or [row["title"] for row in rows if row["selection_id"] in selection.direction_ids] != fixed.directions
                or selection.custom_directions != fixed.custom_directions):
            raise ValueError("Confirmed question selection changed")
        accepted_ids = set(selection.direction_ids)
    else:
        accepted_ids = {row["selection_id"] for row in rows if row["title"] in fixed.directions}
    questions = [{key: value for key, value in row.items() if key not in {"group", "title", "selection_id", "default_checked"}}
                 for row in rows if row["selection_id"] in accepted_ids]
    for text in fixed.custom_directions:
        # The confirmation itself supplies provenance. Object-less ordinary
        # research is valid; explicitly named sides narrow a custom question.
        from deep_research.accepted_research_scope import _named_objects
        objects = [obj.model_dump() for obj in fixed.objects]
        from deep_research.research_requirements import extract_urls
        naming = text
        if mapping["version"] == 2:
            for url in extract_urls(text):
                naming = naming.replace(url, " ")
        applicable = _named_objects(naming, objects) or sorted(selected)
        questions.append({"id": "question-" + sha256([proposal.research_id, fixed.turn_id, text, sorted(applicable)])[:20],
                          "text": text, "requirement_index": None, "user_requirement": text,
                          "object_ids": sorted(applicable), "conditions": [], "custom": True})
    if not questions or len(questions) > 64:
        raise ValueError("Question selection limit")
    return questions


def question_display(mapping, proposal):
    """Optional versioned presentation, separate from the strict v1 proposal."""
    if mapping is None or mapping.get("version") != 2:
        return None
    rows = validate_question_map(mapping, proposal)
    return {"version": 1, "research_id": proposal.research_id, "proposal_turn_id": proposal.proposal_turn_id,
            "questions": [{key: row[key] for key in (
                "id", "title", "text", "origin", "default_checked", "object_ids", "conditions")} for row in rows]}


def _total_comparison(text, objects):
    """Recognize only literal total questions; this is not a semantic score."""
    normalize = lambda value: re.sub(r"[\W_]+", "", value).casefold()
    names = {normalize(obj.name) for obj in objects if obj.selected}
    value = normalize(text)
    if len(names) < 2 or any(not name or name not in value for name in names):
        return False
    for name in sorted(names, key=len, reverse=True):
        value = value.replace(name, "")
    return bool(re.fullmatch(
        r"(?:请|帮我|了解|一下|研究|分析|比较|对比|区别|差异|不同|核心|主要|是什么|有什么|有何|"
        r"什么|哪些|的|和|与|跟|及|之间|compare|comparison|differences?|different|between|what|"
        r"are|is|the|core|main|vs|versus|and|or|their|an|a)+", value))


def recommendation_notice(questions, requirements, *, objects=()):
    """Detect observable insufficiency without a paid semantic judge."""
    if not questions or not any(question.origin is not None for question in questions):
        return None
    normalize = lambda text: re.sub(r"[\s，,。.!！?？]+", "", text).casefold()
    if len(questions) == 1 and questions[0].origin != "explicit" and any(
            normalize(questions[0].text) == normalize(text) for text in requirements):
        return "本次建议尚未细分，当前仅保留总题。可编辑或确认合法范围；尚不能据此核对多个取舍。"
    if any(question.origin is not None and question.requirement_index < len(requirements)
           and _total_comparison(requirements[question.requirement_index], objects)
           and _total_comparison(question.text, objects) for question in questions):
        return "本次建议仍包含尚未细分的总题。可编辑或确认合法范围；当前建议尚不能证明各项有独立取舍。"
    return None


def question_directions(questions):
    """Compatibility projection: one accepted question, no punctuation parsing."""
    from deep_research.accepted_research_scope import dimension_id
    directions = []
    for question in questions:
        conditions = question["conditions"]
        dimensions = list(dict.fromkeys([question["text"], *(item["text"] for item in conditions)]))
        relations = {identity: [question["text"], *(item["text"] for item in conditions
                                                  if not item["object_ids"] or identity in item["object_ids"])]
                     for identity in question["object_ids"]}
        directions.append({"id": question["id"], "source_direction_id": question["id"], "text": question["text"],
                           "object_ids": question["object_ids"], "dimensions": dimensions,
                           "dimension_ids": {dimension_id(question["id"], text): text for text in dimensions},
                           "object_dimensions": relations})
    return directions


def scope_meaning(scope):
    """Stable authorization digest excludes group, title, and display ordering."""
    return {"version": scope["version"], "schema_revision": scope.get("schema_revision"),
            "research_id": scope["research_id"], "turn_id": scope["turn_id"],
            "proposal_turn_id": scope.get("proposal_turn_id"),
            "objects": sorted(scope["objects"], key=lambda item: item["id"]),
            "questions": sorted([{**row, "object_ids": sorted(row["object_ids"]),
                                  "conditions": sorted(row["conditions"], key=canonical)}
                                 for row in scope.get("questions", [])], key=lambda item: item["id"]),
            **{key: sorted(scope.get(key, [])) for key in (
                "excluded", "excluded_objects", "excluded_object_aliases", "required_pages", "locator_pages", "source_rules")},
            **({"question_policy_version": 2,
                "unselected_questions": sorted([{key: row[key] for key in ("id", "text", "object_ids")}
                                                 for row in scope.get("unselected_questions", [])], key=lambda item: item["id"])}
               if scope.get("question_policy_version") == 2 else {})}


def scope_digest(scope):
    return sha256(scope_meaning(scope))


def question_result_summary(scope, coverage):
    """Separate unassessed questions from actual limitations; invent no answers."""
    rows = {row["id"]: row for row in coverage.get("directions", [])}
    return {"version": 1, "research_id": scope["research_id"], "scope_sha256": scope_digest(scope),
            "questions": [{"id": question["id"], "status": rows.get(question["id"], {}).get("status", "pending"),
                           "pending": deepcopy(rows.get(question["id"], {}).get("pending", [])),
                           "source_urls": list(rows.get(question["id"], {}).get("source_urls", [])),
                           "active_gap_ids": [gap["gap_id"] for gap in rows.get(question["id"], {}).get("active_gaps", [])]}
                          for question in scope["questions"]],
            "has_independent_limits": bool(coverage.get("required_pages_missing") or any(
                row.get("status") == "limited" or row.get("gaps") or row.get("conflicts") for row in rows.values()))}
