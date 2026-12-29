
"""
多智能体研究监督者 (Multi-Agent Research Supervisor) 的状态定义。

本模块定义了多智能体研究监督者工作流所使用的状态对象与工具，
涵盖了协调状态 (coordination state) 以及研究工具。
"""

import operator
from typing_extensions import Annotated, TypedDict, Sequence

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
    scoping: dict
    coverage_requirements: list[dict]
    research_coverage: dict

MAX_CONCURRENT_RESEARCHERS = 3


class ResearchDelegation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    research_topic: str = Field(
        min_length=1, description="Describe one independent research topic and its evidence requirements.",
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
    evidence_gap: str | None = Field(default=None, max_length=1000,
                                     description="Concrete missing condition or conflict for a follow-up; empty on initial discovery.")


class InitialResearchPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    delegations: list[ResearchDelegation] = Field(min_length=1, max_length=MAX_CONCURRENT_RESEARCHERS)


@tool
class ConductResearch(ResearchDelegation):
    """委派独立研究。仅在该任务缺少用户独有信息时填写待答问题。"""


class CoverageFinding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    direction_id: str = Field(min_length=1, max_length=128)
    source_urls: list[str] = Field(default=[], max_length=80)
    gaps: list[str] = Field(default=[], max_length=32)
    conflicts: list[str] = Field(default=[], max_length=32)


@tool
class ResearchComplete(BaseModel):
    """用于标示研究流程已经完成的工具。"""
    coverage: list[CoverageFinding] = Field(default=[], max_length=32,
                                description="One finding per confirmed direction: direction_id, source_urls, gaps, conflicts. Use only actual accepted sources.")
