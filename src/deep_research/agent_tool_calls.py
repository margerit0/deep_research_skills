"""Validate whole tool decisions before any execution, reservation or cache key.

Only schema-owned paths and controlled positions enter correction instructions.
The original assistant payload never becomes a correction prompt or evidence.
"""

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field
import json

from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from pydantic import TypeAdapter, ValidationError

from deep_research.structured_output_fallback import _schema_error_field, _validation_rule


@dataclass
class ToolIssue:
    position: int
    name: str
    path: str
    code: str
    rule: str
    call_id: str | None = None
    correctable: bool = True

    def public(self):
        return {key: getattr(self, key) for key in ("position", "name", "path", "code", "rule", "call_id", "correctable")}


@dataclass
class ToolBatch:
    calls: list = field(default_factory=list)
    issues: list[ToolIssue] = field(default_factory=list)
    findings: list = field(default_factory=list)
    plans: dict = field(default_factory=dict)

    @property
    def needs_correction(self):
        return any(issue.correctable for issue in self.issues)

    def snapshot(self):
        return {"calls": self.calls, "issues": [issue.public() for issue in self.issues], "findings": self.findings}

    @classmethod
    def restore(cls, value):
        return cls(value["calls"], [ToolIssue(**item) for item in value["issues"]], value["findings"])


def _identity(value):
    # IDs are paired locally, never repeated in a trusted instruction.
    return value if isinstance(value, str) and value.strip() and len(value) <= 128 else None


def validate_tool_calls(response, tools, *, semantic=None, forbidden_tools=()):
    """Isolate conflicting ID groups; retain every independently valid action."""
    schemas = {tool.name: tool.get_input_schema() for tool in tools}
    batch = ToolBatch()
    calls = [*getattr(response, "tool_calls", []), *getattr(response, "invalid_tool_calls", [])]
    identities = Counter(_identity(call.get("id")) for call in calls)
    for position, original in enumerate(calls, 1):
        name = original.get("name")
        known = name in schemas
        label = name if known else "tool"
        call_id = _identity(original.get("id"))
        def issue(path, code, rule, *, correctable=True):
            batch.issues.append(ToolIssue(position, label, path, code, rule, call_id, correctable))
        if call_id is None or identities[call_id] > 1:
            call_id = None
            issue("id", "call_identity", "调用身份必须非空且在本批内唯一；按受控位置返回修正项")
            continue
        if not known:
            issue("name", "tool_permission" if name in forbidden_tools else "unknown_tool",
                  "只能使用本次提供的工具；删除未授权工具", correctable=name not in forbidden_tools)
            continue
        args = original.get("args")
        if original.get("type") == "invalid_tool_call" or isinstance(args, str):
            # A complete bad JSON is content, never a transient stream failure.
            issue("args", "json_invalid", "返回完整 JSON 参数对象，检查引号、逗号及括号")
            continue
        if not isinstance(args, dict):
            issue("args", "dict_type", "参数必须为 JSON 对象")
            continue
        args = deepcopy(args)
        schema = schemas[name]
        document = schema.model_json_schema()
        # Optional observations can stand alone; one bad observation must not
        # invalidate the delegation or erase other already-visible judgments.
        if "coverage" in args and "coverage" in schema.model_fields:
            coverage = args.pop("coverage")
            findings = []
            if isinstance(coverage, list):
                annotation = schema.model_fields["coverage"].annotation
                item_type = annotation.__args__[0]
                for index, item in enumerate(coverage[:32]):
                    try:
                        findings.append(TypeAdapter(item_type).validate_python(item, strict=True).model_dump(exclude_none=True))
                    except ValidationError:
                        issue(f"args.coverage.{index}", "optional_observation", "该可选观察未通过校验，已隔离", correctable=False)
            else:
                issue("args.coverage", "optional_observation", "覆盖观察必须为数组，已隔离", correctable=False)
            args["coverage"] = findings
            batch.findings.extend(findings)
        before = len(batch.issues)
        for key in args.keys() - schema.model_fields.keys():
            issue("args", "extra_forbidden", "删除 schema 未声明的参数属性")
        try:
            parsed = schema.model_validate(args, strict=True)
        except ValidationError as exc:
            for item in exc.errors(include_input=False, include_url=False)[:64]:
                path, node = _schema_error_field(document, item["loc"])
                rule = _validation_rule(item, node)
                code = item["type"] if rule != "请核对字段类型及取值约束" else "validation"
                issue("args" + ("." + path if path != "JSON" else ""), code, rule)
            continue
        if len(batch.issues) != before:
            continue
        normalized = parsed.model_dump(exclude_none=True)
        # Tool function schemas do not necessarily have string constraints.
        empty = [key for key, value in normalized.items() if isinstance(value, str) and not value.strip()]
        for key in empty:
            issue(f"args.{key}", "string_too_short", "提供非空的具体文本")
        if empty:
            continue
        if semantic:
            problem = semantic(name, normalized)
            if problem:
                path, code, rule, correctable = problem
                issue(path, code, rule, correctable=correctable)
                continue
        batch.calls.append({"name": name, "id": call_id, "args": normalized, "type": "tool_call"})
    return batch


def paired_history(messages):
    """Keep only assistant calls with exactly one corresponding tool receipt."""
    result = []
    index = 0
    while index < len(messages):
        message = messages[index]
        index += 1
        if isinstance(message, ToolMessage):
            continue
        if not isinstance(message, AIMessage) or not message.tool_calls:
            if not isinstance(message, AIMessage) or not message.invalid_tool_calls:
                result.append(message)
            continue
        receipts = []
        while index < len(messages) and isinstance(messages[index], ToolMessage):
            receipts.append(messages[index])
            index += 1
        counts = Counter(receipt.tool_call_id for receipt in receipts)
        ids = Counter(call.get("id") for call in message.tool_calls)
        allowed = {call["id"] for call in message.tool_calls
                   if _identity(call.get("id")) and ids[call["id"]] == counts[call["id"]] == 1}
        calls = [call for call in message.tool_calls if call["id"] in allowed]
        if calls:
            metadata = {key: value for key, value in message.response_metadata.items()
                        if key not in {"atlas_coverage_snapshot", "atlas_independent_coverage", "atlas_rejected_plans"}}
            result.append(message.model_copy(update={"tool_calls": calls, "invalid_tool_calls": [], "response_metadata": metadata,
                                                     **({"content": ""} if message.invalid_tool_calls else {})}))
            result.extend(receipt for receipt in receipts if receipt.tool_call_id in allowed)
        elif message.content and not message.invalid_tool_calls:
            result.append(message.model_copy(update={"tool_calls": [], "invalid_tool_calls": []}))
    return result


def correction_messages(messages, batch, *, first=False, role="SUPERVISOR"):
    positions = sorted({issue.position for issue in batch.issues if issue.correctable})
    detail = [f"第 {item.position} 个调用 {item.name} 的 {item.path}：{item.rule} [{item.code}]"
              for item in batch.issues if item.correctable]
    instruction = ("本轮工具决定尚未通过校验。只纠正以下受控位置；保留原任务、已确认范围和已有材料。\n"
                   + "\n".join(dict.fromkeys(detail))[:10000]
                   + "\n已合法的调用已冻结，勿重复、改目标或新增其他动作。"
                   "返回工具调用，以 repair_<原位置> 为调用 ID，例如 repair_1；这些位置由程序分配。")
    if first:
        instruction += "首轮必须使用 ConductResearch 提交实际委派，提供非空研究主题和取证要求；不要提前收尾。"
    elif role == "SUPERVISOR":
        instruction += ("ConductResearch 必须有非空 research_topic 和取证要求；"
                        "若仅汇总已有材料并结束，使用 ResearchComplete，可同时提交 coverage。")
    else:
        instruction += ("保持原研究员工具及任务归属；搜索必须包含具体查询关键词。"
                        "只使用本次提供且已授权的工具，不能新增用户提问或扩大研究范围。")
    if len(positions) == 1:
        instruction += "本次只有一个坏位置，可返回唯一修正项。"
    return [*paired_history(messages), SystemMessage(content=instruction)]


def merge_correction(batch, corrected, tools, *, semantic=None, first=False):
    """Map to controlled positions, never authorize via arbitrary new model IDs."""
    verified = validate_tool_calls(corrected, tools, semantic=semantic)
    targets = {item.position: item for item in batch.issues if item.correctable}
    selected, used = [], set()
    frozen_ids = {call["id"] for call in batch.calls}
    frozen_values = {(call["name"], json.dumps(call["args"], sort_keys=True, ensure_ascii=False)) for call in batch.calls}
    candidates = [call for call in verified.calls if call["id"] not in frozen_ids and
                  (call["name"], json.dumps(call["args"], sort_keys=True, ensure_ascii=False)) not in frozen_values]
    accepted_ids = set(frozen_ids)
    for call in candidates:
        position = next((index for index in targets if call["id"] == f"repair_{index}"), None)
        if position is None and len(targets) == 1 and len(candidates) == 1:
            position = next(iter(targets))
        if position is None or position in used:
            continue
        target = targets[position]
        if call["name"] == "ResearchComplete":
            if first or any(item["name"] == "ConductResearch" for item in batch.calls):
                continue
        elif target.name != "tool" and call["name"] != target.name:
            continue
        used.add(position)
        # Original unique IDs keep task identities stable across correction.
        identity = target.call_id if target.call_id and target.call_id not in accepted_ids else f"validated_{position}"
        while identity in accepted_ids:
            identity += "_valid"
        accepted_ids.add(identity)
        selected.append({**call, "id": identity})
    return ToolBatch([*batch.calls, *selected],
                     [item for item in batch.issues if not item.correctable or item.position not in used],
                     [*batch.findings, *[item for call in selected for item in call["args"].get("coverage", [])]])


def validated_response(response, batch, *, stop=False, reason=None, corrected=False):
    metadata = {**response.response_metadata,
                "atlas_tool_validation": {"version": 1, "corrected": corrected,
                    "stop": stop, "reason": reason,
                    "codes": list(dict.fromkeys(issue.code for issue in batch.issues))},
                "atlas_independent_coverage": batch.findings}
    return response.model_copy(update={"tool_calls": batch.calls, "invalid_tool_calls": [],
                                       "content": "" if batch.issues or corrected else response.content,
                                       "response_metadata": metadata})
