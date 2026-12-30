"""Question ownership for new proposals, independent of display groups and tasks.

The existing scoping decision extracts questions. This module only checks
references and freezes the user's selection; it never splits prose or calls a model.
"""

from copy import deepcopy
import hashlib
import json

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
    for question in questions:
        if (question.requirement_index >= len(requirements)
                or question.user_requirement not in requirements[question.requirement_index]):
            raise ValueError("Invalid question requirement")
        if not set(question.object_ids) <= selected:
            raise ValueError("Invalid question objects")
        if selected and not question.object_ids:
            raise ValueError("Missing question objects")
    return questions


def _meaning(question):
    return {"text": question.text, "requirement_index": question.requirement_index,
            "user_requirement": question.user_requirement,
            "object_ids": sorted(question.object_ids),
            "conditions": sorted([{"text": item.text, "object_ids": sorted(item.object_ids)}
                                  for item in question.conditions], key=canonical)}


def question_map(decision, research_id, turn_id, requirements):
    check_questions(decision.questions, decision.objects, requirements)
    questions, directions = [], []
    for question in decision.questions:
        meaning = _meaning(question)
        identity = "question-" + sha256([research_id, meaning])[:20]
        questions.append({"id": identity, **meaning, "selection_id": identity,
                          "group": question.group, "title": question.title or question.text})
        directions.append(Direction(id=identity, title=question.title or question.text, checked=question.checked))
    unique(row["id"] for row in questions)
    unique(row.title for row in directions)
    return {"version": 1, "research_id": research_id, "proposal_turn_id": turn_id,
            "requirements": list(requirements), "questions": questions,
            "selection_ids": [row.id for row in directions]}, directions


def validate_question_map(mapping, proposal):
    if (not isinstance(mapping, dict) or type(mapping.get("version")) is not int or mapping["version"] != 1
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
    parsed = []
    for row, direction in zip(rows, proposal.directions):
        if not isinstance(row, dict) or row.get("selection_id") != direction.id or row.get("title") != direction.title:
            raise ValueError("Question proposal changed")
        question = ProposedQuestion.model_validate({key: row[key] for key in (
            "id", "text", "requirement_index", "user_requirement", "object_ids", "conditions", "group", "title")})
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
    questions = [{key: value for key, value in row.items() if key not in {"group", "title", "selection_id"}}
                 for row in rows if row["title"] in fixed.directions]
    for text in fixed.custom_directions:
        # The confirmation itself supplies provenance. Object-less ordinary
        # research is valid; explicitly named sides narrow a custom question.
        from deep_research.accepted_research_scope import _named_objects
        objects = [obj.model_dump() for obj in fixed.objects]
        applicable = _named_objects(text, objects) or sorted(selected)
        questions.append({"id": "question-" + sha256([proposal.research_id, fixed.turn_id, text, sorted(applicable)])[:20],
                          "text": text, "requirement_index": None, "user_requirement": text,
                          "object_ids": sorted(applicable), "conditions": [], "custom": True})
    if not questions or len(questions) > 64:
        raise ValueError("Question selection limit")
    return questions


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
                "excluded", "excluded_objects", "excluded_object_aliases", "required_pages", "locator_pages", "source_rules")}}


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
