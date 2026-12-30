"""Versioned scope operations and replacement checkpoint data. No graph imports."""

import ipaddress
import re
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, StringConstraints, field_validator, model_validator

from deep_research.research_requirements import normalized_url

Id = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")]
Identity = Annotated[str, StringConstraints(min_length=1, max_length=128)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
CONFIRM = "确认并开始研究"
SWITCH = "切换研究对象"
RETRY = "重新生成提案"


def unique(items):
    values = [value.casefold() for value in items]
    if len(set(values)) != len(values):
        raise ValueError("Duplicate scope values")


def public_url(url: str) -> str:
    if not normalized_url(url) or len(url) > 2048:
        raise ValueError("Invalid source URL")
    parts = urlsplit(url)
    host = parts.hostname.rstrip(".")
    if (
        parts.username is not None
        or not host
        or host.endswith((".local", ".internal", ".localhost"))
        or re.search(r"(?i)(?:token|secret|password|signature|api[_-]?key|auth|credential|session|code|key)=", url)
    ):
        raise ValueError("Private URL")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host or not re.fullmatch(r"[a-zA-Z0-9.-]+\.[a-zA-Z][a-zA-Z0-9-]*", host):
            raise ValueError("Invalid host") from None
    else:
        if not address.is_global or address.is_multicast:
            raise ValueError("Private address")
    return url


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Selection(Strict):
    objects: dict[Id, Id] = Field(max_length=16)
    direction_ids: list[Id] = Field(max_length=32)
    custom_directions: list[Text] = Field(max_length=32)

    @model_validator(mode="after")
    def distinct(self) -> Self:
        unique(self.direction_ids)
        unique(self.custom_directions)
        return self


class Versioned(Strict):
    version: Literal[1]

    @field_validator("version", mode="before")
    @classmethod
    def integer_version(cls, value):
        if type(value) is not int:
            raise ValueError("Invalid version")
        return value


class Start(Versioned):
    action: Literal["start"]


class Edit(Versioned):
    action: Literal["switch", "revise", "confirm"]
    base_turn_id: Identity
    selection: Selection

    @model_validator(mode="after")
    def has_direction(self) -> Self:
        if self.action == "confirm" and not (
            self.selection.direction_ids or self.selection.custom_directions
        ):
            raise ValueError("Empty confirmation")
        return self


Operation = Annotated[Start | Edit, Field(discriminator="action")]


class Source(Strict):
    id: Id
    title: Text
    url: str
    via: Literal["user", "search", "read"]

    _validate_url = field_validator("url")(public_url)


class Candidate(Strict):
    id: Id
    name: Text
    description: Text
    source_ids: list[Id] = Field(min_length=1, max_length=16)


class Subject(Strict):
    slot: Id
    name: Text
    candidates: list[Candidate] = Field(max_length=8)
    selected: Id | None
    status: Literal["recommended", "identified", "missing"]


class Direction(Strict):
    id: Id
    title: Text
    checked: bool


class Chosen(Strict):
    slot: Id
    id: Id
    name: Text
    urls: list[str] = Field(max_length=16)


class ConfirmedScope(Strict):
    turn_id: Identity
    objects: list[Chosen] = Field(max_length=16)
    directions: list[Text] = Field(max_length=32)
    custom_directions: list[Text] = Field(max_length=32)
    excluded: list[Text] = Field(max_length=64)


class Proposal(Versioned):
    _question_map: dict | None = PrivateAttr(default=None)
    research_id: Identity
    proposal_turn_id: Identity
    status: Literal["needs_input", "ready", "confirmed"]
    objects: list[Subject] = Field(max_length=16)
    sources: list[Source] = Field(max_length=32)
    directions: list[Direction] = Field(max_length=32)
    notice: Text | None = None
    excluded: list[Text] = Field(default_factory=list, max_length=32)
    confirmed_scope: ConfirmedScope | None = None
    # Failed revisions keep the user's last edits separately from model output.
    draft: Selection | None = None

    @model_validator(mode="after")
    def references(self) -> Self:
        source_ids = {s.id for s in self.sources}
        unique(s.id for s in self.sources)
        unique(o.slot for o in self.objects)
        unique(c.id for o in self.objects for c in o.candidates)
        unique(d.id for d in self.directions)
        unique(d.title for d in self.directions)
        if any(d.title in self.excluded for d in self.directions):
            raise ValueError("Excluded direction")
        for obj in self.objects:
            for candidate in obj.candidates:
                unique(candidate.source_ids)
                if re.search(r"(?i)https?://", candidate.name + candidate.description):
                    raise ValueError("Candidate links must come from the source table")
                if not source_ids.issuperset(candidate.source_ids):
                    raise ValueError("Unknown source")
            if obj.status == "missing":
                if self.status != "needs_input" or obj.selected is not None:
                    raise ValueError("Unresolved object")
            elif obj.selected not in {c.id for c in obj.candidates}:
                raise ValueError("Unknown recommended candidate")
        if self.status != "needs_input" and not self.directions:
            raise ValueError("No directions")
        if (self.status == "confirmed") != (self.confirmed_scope is not None):
            raise ValueError("Confirmation mismatch")
        if self.confirmed_scope:
            scope = self.confirmed_scope
            selection = Selection(
                objects={o.slot: o.id for o in scope.objects},
                direction_ids=[d.id for d in self.directions if d.title in scope.directions],
                custom_directions=scope.custom_directions,
            )
            if self.snapshot(selection, scope.turn_id) != scope:
                raise ValueError("Invalid confirmed scope")
        return self

    def check(self, operation: Edit):
        if self.status == "confirmed" or self.proposal_turn_id != operation.base_turn_id:
            raise ValueError("Inactive version")
        selection = operation.selection
        choices = {o.slot: o.selected for o in self.objects if o.selected}
        if operation.action == "switch":
            options = {o.slot: {c.id for c in o.candidates} for o in self.objects}
            if (
                choices == selection.objects
                or not choices.keys() <= selection.objects.keys()
                or any(v not in options.get(k, set()) for k, v in selection.objects.items())
            ):
                raise ValueError("Invalid switch")
        elif choices != selection.objects:
            raise ValueError("Object mismatch")
        if operation.action == "confirm" and self.status != "ready":
            raise ValueError("Proposal incomplete")
        if not {d.id for d in self.directions}.issuperset(selection.direction_ids):
            raise ValueError("Unknown direction")
        unique(
            [d.title for d in self.directions if d.id in selection.direction_ids]
            + selection.custom_directions
        )

    def snapshot(self, selection: Selection, turn_id: str) -> ConfirmedScope:
        sources = {s.id: s.url for s in self.sources}
        chosen = [
            Chosen(slot=o.slot, id=c.id, name=c.name, urls=[sources[i] for i in c.source_ids])
            for o in self.objects
            for c in o.candidates
            if c.id == o.selected
        ]
        directions = [d.title for d in self.directions if d.id in selection.direction_ids]
        if not directions and not selection.custom_directions:
            raise ValueError("Empty selection")
        excluded = [
            *self.excluded,
            *(d.title for d in self.directions if d.id not in selection.direction_ids),
        ]
        return ConfirmedScope(
            turn_id=turn_id,
            objects=chosen,
            directions=directions,
            custom_directions=selection.custom_directions,
            excluded=[
                t for t in dict.fromkeys(excluded) if t not in directions + selection.custom_directions
            ],
        )


def verify_progress(record, state, node):
    """Verify both the checkpoint and the durable intent before doing any work."""
    raw = record["payload"]["scope"]
    op = Start.model_validate(raw) if raw["action"] == "start" else Edit.model_validate(raw)
    if (
        state.get("active_research_id") != record["research_id"]
        or state.get("active_turn_id") != record["turn_id"]
    ):
        raise ValueError("Wrong scope owner")
    if isinstance(op, Start):
        if node != "clarify_with_user" or state.get("scoping"):
            raise ValueError("Unexpected start")
        return op
    proposal = Proposal.model_validate(state.get("scoping"))
    if (
        proposal.research_id != record["research_id"]
        or proposal.proposal_turn_id != op.base_turn_id
        or op.base_turn_id != record["payload"]["expected_turn_id"]
    ):
        raise ValueError("Wrong proposal")
    if node == "clarify_with_user":
        proposal.check(op)
    else:
        if op.action != "confirm" or proposal.status != "confirmed":
            raise ValueError("Unconfirmed scope")
        proposal.model_copy(update={"status": "ready", "confirmed_scope": None}).check(op)
        if proposal.confirmed_scope != proposal.snapshot(op.selection, record["turn_id"]):
            raise ValueError("Selection changed")
    return op
