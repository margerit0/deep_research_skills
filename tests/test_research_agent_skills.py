"""Integration tests for research_agent_skills.

Tests don't hit real LLMs or Tavily; they verify:
- the graph compiles
- compress_research filters non-search ToolMessages out of raw_notes
- the prompt template includes all discovered skills
"""

import os
import unittest
from unittest.mock import MagicMock, patch

# Module-level side effects in utils.py and model_config require these env vars
# before any deep_research import.
os.environ.setdefault("RESEARCHER_MODEL", "dummy/model")
os.environ.setdefault("COMPRESSION_MODEL", "dummy/model")
os.environ.setdefault("SUMMARIZATION_MODEL", "dummy/model")
os.environ.setdefault("LLM_API_KEY", "test-key")
os.environ.setdefault("OPENAI_API_KEY", "test-key")
os.environ.setdefault("TAVILY_API_KEY", "test-key")

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage  # noqa: E402


class AgentCompilationTests(unittest.TestCase):
    def test_agent_compiles(self):
        from deep_research.research_agent_skills import (
            researcher_agent_skills,
        )

        self.assertIsNotNone(researcher_agent_skills)


class CompressResearchFilterTests(unittest.TestCase):
    def test_compress_research_filters_non_search_tool_messages(self):
        from deep_research import research_agent_skills as mod

        fake_response = MagicMock()
        fake_response.content = "压缩后摘要"

        with patch.object(mod, "compress_model") as mock_model:
            mock_model.invoke.return_value = fake_response

            state = {
                "researcher_messages": [
                    HumanMessage(content="研究 X"),
                    AIMessage(content="规划阶段"),
                    ToolMessage(
                        content="SKILL_BODY_TEXT",
                        name="load_skill",
                        tool_call_id="1",
                    ),
                    ToolMessage(
                        content="TAVILY_RESULT_TEXT",
                        name="tavily_search",
                        tool_call_id="2",
                    ),
                    ToolMessage(
                        content="TAVILY_RESULT_TEXT",
                        name="tavily_search",
                        tool_call_id="duplicate",
                    ),
                    ToolMessage(
                        content="REFLECTION_TEXT",
                        name="think_tool",
                        tool_call_id="3",
                    ),
                ],
            }

            result = mod.compress_research(state)

        raw = "\n".join(result["raw_notes"])
        self.assertEqual(raw.count("TAVILY_RESULT_TEXT"), 2)
        sent = mock_model.invoke.call_args.args[0]
        self.assertEqual(sum(m.content == "TAVILY_RESULT_TEXT" for m in sent), 1)
        self.assertNotIn("SKILL_BODY_TEXT", raw)
        self.assertNotIn("REFLECTION_TEXT", raw)
        self.assertIn("规划阶段", raw)  # AIMessage 应保留
        self.assertEqual(result["compressed_research"], "压缩后摘要")


class SearchReuseTests(unittest.TestCase):
    def test_site_only_search_is_returned_to_worker_for_correction(self):
        from deep_research import research_agent_skills as mod, utils

        url = "https://docs.python.org/3.13/howto/free-threading-python.html"
        site_only = url.removeprefix("https://")
        mock_document = {"url": url, "title": "Python HOWTO", "content": "C extension"}
        bad = AIMessage(content="", tool_calls=[{
            "name": "tavily_search", "id": "invalid", "args": {"query": f"site:{site_only}"},
        }])
        query = f"site:{site_only} GIL C extension"
        good = AIMessage(content="", tool_calls=[{
            "name": "tavily_search", "id": "corrected", "args": {"query": query},
        }])
        # This checks worker query correction, independently of the host's
        # selected HTTP/SOCKS transport. Transport has its own contract tests.
        with patch.object(utils, "synchronous_search_client", side_effect=lambda client: client), \
                patch.object(utils.tavily_client, "search", return_value={"results": [mock_document]}) as search:
            failed = mod.tool_node({"researcher_messages": [bad]})
            error = failed["researcher_messages"][0]
            self.assertEqual((error.tool_call_id, error.status), ("invalid", "error"))
            self.assertIn("关键词", error.content)
            search.assert_not_called()
            self.assertFalse(mod.compress_research(failed)["evidence_missing"])

            repaired = mod.tool_node({**failed, "researcher_messages": [bad, error, good]})
            search.assert_called_once()
            self.assertEqual(search.call_args.args[0], query)
            self.assertEqual([source["url"] for source in repaired["sources"]], [url])

    def test_only_successful_identical_searches_are_reused_within_a_worker(self):
        from deep_research import research_agent_skills as mod
        from deep_research.source_evidence import record_source_evidence

        url = "https://example.com/v1"
        query = {"query": "site:example.com verification"}
        result = f"--- SOURCE 1: Official ---\nURL: {url}\n\nSUMMARY:\nA useful fact."
        empty_result = "No valid search results found"

        def search_call(call_id, args):
            return {"name": "tavily_search", "id": call_id, "args": args}

        def invoke_search(name, args, constraints):
            if search.call_count == 1:
                return empty_result
            record_source_evidence(url, {"raw_content": "A useful fact."})
            return result

        first = AIMessage(content="", tool_calls=[search_call("first", query)])
        next_round = AIMessage(content="", tool_calls=[
            search_call("retry", query), search_call("duplicate", query),
        ])
        last_round = AIMessage(content="", tool_calls=[
            search_call("again", {"query": " site:example.com verification ", "topic": "general", "max_results": 3}),
            search_call("different", {**query, "max_results": 1}),
            search_call("news", {**query, "topic": "news"}),
            search_call("changed", {"query": "site:example.com verification limits"}),
        ])

        with patch.object(mod, "_invoke_tool", side_effect=invoke_search) as search:
            initial = mod.tool_node({"researcher_messages": [first]})
            self.assertEqual(initial["researcher_messages"][0].content, empty_result)
            history = [first, *initial["researcher_messages"], next_round]
            retried = mod.tool_node({**initial, "researcher_messages": history})
            self.assertEqual(search.call_count, 2)
            self.assertEqual(len(retried["source_evidence"]), 1)

            history += [*retried["researcher_messages"], last_round]
            latest = mod.tool_node({**retried, "researcher_messages": history})
            self.assertEqual(search.call_count, 5)
            self.assertEqual(len(latest["source_evidence"]), 1)
            messages = [*retried["researcher_messages"], *latest["researcher_messages"]]
            self.assertEqual([msg.tool_call_id for msg in messages],
                             ["retry", "duplicate", "again", "different", "news", "changed"])
            self.assertTrue(all(msg.content == result for msg in messages))

            other_worker = mod.tool_node({"researcher_messages": [first]})
            self.assertEqual(other_worker["researcher_messages"][0].content, result)
            self.assertEqual(search.call_count, 6)


class PromptIntegrationTests(unittest.TestCase):
    def test_prompt_includes_all_skills(self):
        from deep_research.prompts import (
            research_agent_prompt_with_skills,
        )
        from deep_research.skills_loader import (
            SKILLS_METADATA,
            format_skills_index,
        )
        from deep_research.utils import get_today_str

        prompt = research_agent_prompt_with_skills.format(
            date=get_today_str(),
            skills_index=format_skills_index(),
        )

        self.assertGreater(len(SKILLS_METADATA), 0, "应至少加载到一个 skill")
        for skill in SKILLS_METADATA:
            self.assertIn(skill["name"], prompt)
            self.assertIn(skill["description"], prompt)


class TemplateFollowStrengthTests(unittest.TestCase):
    """Todo 2: lift skill-template following from 部分 (1/3) toward 完全 (≥3/3).

    Single-agent mode was already 3/3 after the B 补救 commit; supervisor-dispatch
    mode was still 0/3 in C 验证. The fix uses mandatory phrasing in two layers:
    prompt step 0 + each補齐 skill's query-pattern intro line.
    """

    def test_prompt_step_0_mandates_literal_skill_templates(self):
        from deep_research.prompts import (
            research_agent_prompt_with_skills,
        )

        # Sentinel phrase added to step 0. If a future refactor renames the
        # phrasing, update this assertion deliberately rather than删 the test.
        self.assertIn(
            "首次 tavily_search 必须直接复用 skill",
            research_agent_prompt_with_skills,
            "step 0 should mandate literal reuse of loaded skill templates",
        )

    def test_each_补齐_skill_has_mandatory_query_pattern_intro(self):
        from deep_research.skills_loader import load_skill

        # academic-research was the reference skill from day one and intentionally
        # does not follow the mandatory-phrasing pattern; only the 3 补齐 skills do.
        for name in ("product-comparison", "news-timeline", "people-research"):
            body = load_skill.invoke({"skill_name": name})
            self.assertIn(
                "第一次搜索必须",
                body,
                f"{name} 「查询模式」段应使用必须性措辞 (Todo 2)",
            )


class CompressModelRetryTests(unittest.TestCase):
    """Todo 3: compress_model must self-heal transient 503s via .with_retry().

    Provider 在长 context (~50-100K token) compress 单步偶发返回 HTML 错误页, A
    任务 4 query 中 2 次 / B 验证 3/3 query 全部 503. retry 让短暂的 provider
    抖动可自愈, 不让一次失败拖垮整个 research 节点.
    """

    def test_compress_model_uses_application_budget(self):
        from deep_research import research_agent_skills as mod
        self.assertEqual(mod.compress_model.max_retries, 0)

    def test_retry_recovers_from_transient_error(self):
        """Behavioral: 第一次 invoke 抛 503, 第二次成功 → compress_research 拿到成功结果.

        换掉 mod.compress_model 为同样 .with_retry 包装的 flaky lambda
        (no jitter, instant retry), 确认 compress_research 走通整条调用链.
        """
        from langchain_core.runnables import RunnableLambda

        from deep_research import research_agent_skills as mod

        attempts = {"n": 0}
        fake_response = MagicMock()
        fake_response.content = "成功-在重试后"

        def flaky(_messages):
            attempts["n"] += 1
            if attempts["n"] == 1:
                # 模拟 provider 返回 HTML 错误页时 openai SDK 抛的 InternalServerError
                raise RuntimeError("503 InternalServerError")
            return fake_response

        flaky_model = RunnableLambda(flaky).with_retry(
            stop_after_attempt=3,
            wait_exponential_jitter=False,  # 单测不真等
        )

        with patch.object(mod, "compress_model", flaky_model):
            state = {
                "researcher_messages": [
                    HumanMessage(content="topic"),
                    # 需要至少一条真实 tavily_search 结果, 否则无结果防御会在
                    # 调用 compress_model 之前短路返回失败标记 (见 _has_real_search_results)。
                    ToolMessage(
                        content="1. Source: example.com — 真实搜索结果",
                        name="tavily_search",
                        tool_call_id="t1",
                    ),
                ],
            }
            result = mod.compress_research(state)

        self.assertEqual(attempts["n"], 2, "应在第二次尝试成功")
        self.assertEqual(result["compressed_research"], "成功-在重试后")


if __name__ == "__main__":
    unittest.main()
