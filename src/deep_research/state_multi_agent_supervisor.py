
"""
多智能体研究监督者 (Multi-Agent Research Supervisor) 的状态定义。

本模块定义了多智能体研究监督者工作流所使用的状态对象与工具，
涵盖了协调状态 (coordination state) 以及研究工具。
"""

import operator
from typing_extensions import Annotated, TypedDict, Sequence, Literal

from langchain_core.messages import BaseMessage
from langchain_core.tools import tool
from langgraph.graph.message import add_messages
from pydantic import BaseModel, ConfigDict, Field
from deep_research.workflow_contract import ResearchError, ResearchSource
from deep_research.research_requirements import ResearchConstraints
from deep_research.source_evidence import SourceEvidence

class SupervisorState(TypedDict):
    """
    多智能体研究监督者的状态。

    负责管理监督者与研究智能体之间的协调，追踪研究进展，
    并累积来自多个子智能体的研究发现。
    """

    # 与监督者 (Supervisor) 交互以进行协调与决策的对话消息记录
    supervisor_messages: Annotated[Sequence[BaseMessage], add_messages]
    # 指引整体研究方向的详细研究简报 (Research brief)
    research_brief: str
    user_requirements: str
    research_constraints: ResearchConstraints
    # 经过清洗与结构化处理，可直接用于生成最终报告的研究笔记
    notes: Annotated[list[str], operator.add] = []
    # 用于追踪已执行研究迭代次数的计数器
    research_iterations: int = 0
    # 在子智能体研究过程中收集的、未经处理的原始研究笔记
    raw_notes: Annotated[list[str], operator.add] = []
    supervisor_status: str
    research_errors: list[ResearchError]
    sources: list[ResearchSource]
    source_evidence: list[SourceEvidence]
    effective_config: dict
    workflow_binding: dict
    scoping: dict
    scoping_question_map: dict
    execution_plans: dict
    coverage_requirements: list[dict]
    research_coverage: dict
    research_id: str
    turn_id: str
    task_records: list[dict]
    rejected_plans: list[dict]
    research_stop_reason: str
    question_results: dict

MAX_CONCURRENT_RESEARCHERS = 3


class CoverageEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    url: str = Field(min_length=1, max_length=4096)
    body_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    text_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class CoverageSupport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    object_id: str | None = Field(default=None, max_length=128)
    dimension: str = Field(min_length=1, max_length=500)
    judgment: str = Field(min_length=1, max_length=1000)
    evidence: list[CoverageEvidence] = Field(min_length=1, max_length=80)


class CoverageGap(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str = Field(min_length=1, max_length=128)
    kind: Literal["condition", "conflict", "required_page"]
    reason: str = Field(min_length=1, max_length=1000)
    object_id: str | None = Field(default=None, max_length=128)
    dimension: str | None = Field(default=None, max_length=500)


class CoverageFinding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    direction_id: str = Field(min_length=1, max_length=128)
    decision_id: str | None = Field(default=None, min_length=1, max_length=128)
    judgment: str | None = Field(default=None, min_length=1, max_length=1000)
    source_urls: list[str] = Field(default=[], max_length=80)
    support: list[CoverageSupport] = Field(default=[], max_length=512)
    gaps: list[str | CoverageGap] = Field(default=[], max_length=32)
    conflicts: list[str | CoverageGap] = Field(default=[], max_length=32)
    after: list[str] = Field(default=[], max_length=64)
    resolves: list[str] = Field(default=[], max_length=64)


class ResearchDelegation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    research_topic: str = Field(
        min_length=1, max_length=12000, description="Describe one independent research topic and its evidence requirements. Required for every delegation; use ResearchComplete to only submit coverage and finish.",
    )
    follow_up_for: str | None = Field(
        default=None, min_length=1, max_length=128,
        description="补查已失败的任务时填写其原任务 ID，普通委派留空。仅关联先前轮次的失败。",
    )
    clarification_question: str | None = Field(
        default=None, min_length=1, max_length=2000,
        description="Only when this task cannot begin without information only the user knows, "
                    "give the question the assigned worker must ask before searching.",
    )
    direction_ids: list[str] = Field(default=[], max_length=32,
                                    description="IDs of confirmed user directions this task covers; do not invent IDs.")
    question_ids: list[str] = Field(default=[], max_length=32,
                                   description="One or more confirmed question IDs. Multiple tasks may investigate distinct conditions of the same question.")
    evidence_role: str | None = Field(default=None, max_length=500,
                                     description="Concrete evidence purpose, such as interface specification or a version exception; not a display heading.")
    object_ids: list[str] = Field(default=[], max_length=16,
                                 description="Accepted object IDs for this task; never use another same-name object.")
    dimensions: list[str] = Field(default=[], max_length=32,
                                 description="Descriptive wording of the accepted dimensions; it does not grant scope permission.")
    dimension_ids: list[str] = Field(default=[], max_length=32,
                                   description="Optional stable dimension IDs from the accepted direction; never invent IDs.")
    evidence_gap: str | None = Field(default=None, max_length=1000,
                                     description="Concrete missing condition or conflict for a follow-up; empty on initial discovery.")
    gap_id: str | None = Field(default=None, min_length=1, max_length=4096,
                               description="Identity of a currently open, scoped coverage gap; prose alone grants no search permission.")
    coverage: list[CoverageFinding] = Field(default=[], max_length=32,
        description="Judgments about already observed evidence, separate from this task's future result.")


class InitialResearchPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    delegations: list[ResearchDelegation] = Field(min_length=1, max_length=MAX_CONCURRENT_RESEARCHERS)


@tool
class ConductResearch(ResearchDelegation):
    """委派真实独立研究，必须给出非空主题与取证要求。仅提交覆盖并结束时用 ResearchComplete。"""


@tool
class ResearchComplete(BaseModel):
    """用于标示研究流程已经完成的工具。"""
    coverage: list[CoverageFinding] = Field(default=[], max_length=32,
                                description="One finding per confirmed direction, with explicit decision_id/judgment, each accepted object's necessary dimensions and same-version evidence. Use only already observed sources.")


class LightCoverageSupport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    object_id: str | None = Field(default=None, max_length=128)
    dimension: str | None = Field(default=None, max_length=500)
    dimension_id: str | None = Field(default=None, max_length=128)
    judgment: str = Field(min_length=1, max_length=1000)
    evidence: list[str] = Field(min_length=1, max_length=80,
        description="Short material IDs from the currently visible snapshot; the program resolves source positions.")


class LightGapEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    material_id: str = Field(min_length=1, max_length=128,
                             description="One short ID actually visible in this decision's material snapshot.")
    role: Literal["capability_table", "integration_guide", "native_feature_list", "official_document",
                  "comparison", "required_page", "terms", "schedule", "quote"]


class LightCoverageGap(CoverageGap):
    category: Literal["pending", "missing_condition", "scope_difference", "conflicting_evidence",
                      "required_page_missing", "required_page_partial", "detail_unavailable"] | None = None
    focus: Literal["native_capability", "integration_capability", "applicable_version", "necessary_condition",
                   "comparable_benchmark", "time_scope", "region_scope"] | None = None
    subject: Literal["subagent", "parallel_workspace", "orchestration", "benchmark", "group_booking",
                     "opening_hours", "holiday_hours", "fees", "accessibility"] | None = None
    dimension_id: str | None = Field(default=None, max_length=128)
    required_url: str | None = Field(default=None, max_length=4096)
    necessity: Literal["necessary", "additional", "undetermined"] | None = Field(default=None,
        description="Additional comparison is not a gap unless required by accepted scope or a conclusion premise.")
    evidence: list[LightGapEvidence] = Field(default=[], max_length=4,
        description="For scope difference or conflict, identify each visible side and its actual role; never invent links.")


class LightCoverageFinding(CoverageFinding):
    support: list[LightCoverageSupport] = Field(default=[], max_length=512)
    gaps: list[str | LightCoverageGap] = Field(default=[], max_length=32)
    conflicts: list[str | LightCoverageGap] = Field(default=[], max_length=32)


class EvidenceTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    question_id: str = Field(min_length=1, max_length=128)
    object_id: str | None = Field(default=None, max_length=128)
    purpose: str = Field(min_length=1, max_length=2000,
        description="Concrete evidence purpose for this accepted question and primary object. A peer may be relationship context, never an additional independent target.")


class LightResearchDelegation(ResearchDelegation):
    gap_ref: str | None = Field(default=None, min_length=1, max_length=128,
        description="Local id of one verified gap submitted in this same decision. The service binds a stable gap id; prose alone never grants permission.")
    evidence_targets: list[EvidenceTarget] = Field(default=[], max_length=32)
    coverage: list[LightCoverageFinding] = Field(default=[], max_length=32,
        description="Assess already visible material and concrete unresolved conditions within this decision.")


class LightInitialResearchPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    delegations: list[LightResearchDelegation] = Field(min_length=1, max_length=MAX_CONCURRENT_RESEARCHERS)


@tool("ConductResearch")
class LightConductResearch(LightResearchDelegation):
    """按已确认范围委派真实独立研究，必须给出主题与取证要求；可附已有覆盖判断。仅收尾用 ResearchComplete。"""


@tool("ResearchComplete")
class LightResearchComplete(BaseModel):
    """资料足够或没有实质下一步时收尾，保留具体缺口和未判断项。"""
    coverage: list[LightCoverageFinding] = Field(default=[], max_length=32)
