"""Llm agents driven by the scripted client over the fixture corpus."""

import pytest

from researchkit.agents.llm import (
    CritiqueOut,
    ExtractOut,
    JudgeOut,
    LLMJudge,
    PlanOut,
    QueriesOut,
    ReportOut,
)
from researchkit.core.registry import CRITICS, PLANNERS, RESEARCHERS, WRITERS
from researchkit.core.schemas import Finding, Report, SubQuestion
from researchkit.llm.scripted import ScriptedLLM

pytestmark = pytest.mark.anyio

ENERGY = "https://marrow-isle.example/energy"
QUOTE = "The plant has a capacity of 6 megawatts and supplies about 70 percent of the island's electricity."


async def test_planner_assigns_ids_and_caps_sub_questions(make_ctx):
    llm = ScriptedLLM()
    task = {"question": "q", "objective": "o", "boundaries": [], "queries": []}
    llm.add(PlanOut, {"sub_questions": [task, task, task]})
    plan = await PLANNERS.create(
        {"impl": "llm"}, ctx=make_ctx(llm, budget={"max_researchers": 2})
    ).plan("Q")
    assert [s.id for s in plan] == ["s1", "s2"]
    assert plan[0].queries == ["q"]


async def test_researcher_keeps_verbatim_quotes_and_rejects_invented_ones(make_ctx):
    llm = ScriptedLLM()
    llm.add(
        ExtractOut,
        {
            "findings": [
                {"claim": "6 MW plant", "quote": QUOTE, "url": ENERGY},
                {"claim": "made up", "quote": "The plant is nuclear.", "url": ENERGY},
                {"claim": "wrong url", "quote": QUOTE, "url": "https://invented.example/x"},
            ]
        },
    )
    ctx = make_ctx(llm)
    task = SubQuestion(id="s1", question="tidal plant capacity", queries=["tidal plant capacity"])
    result = await RESEARCHERS.create({"impl": "llm", "rounds": 1}, ctx=ctx).research(task)
    assert [f.claim for f in result.findings] == ["6 MW plant"]
    rejected = [e for e in ctx.sink.events if e.event == "finding.rejected"]
    assert len(rejected) == 2


async def test_researcher_runs_a_second_round_when_the_first_finds_little(make_ctx):
    llm = ScriptedLLM()
    llm.add(ExtractOut, {"findings": []})
    llm.add(QueriesOut, {"queries": ["kelp cooperative member farms"]})
    llm.add(ExtractOut, {"findings": []})
    task = SubQuestion(id="s1", question="energy", queries=["tidal plant"])
    await RESEARCHERS.create({"impl": "llm", "hits_per_query": 1}, ctx=make_ctx(llm)).research(task)
    assert [c[0] for c in llm.calls] == ["ExtractOut", "QueriesOut", "ExtractOut"]
    assert "kelp-farming" in llm.calls[2][2]


async def test_researcher_marks_page_text_as_untrusted(make_ctx):
    llm = ScriptedLLM()
    llm.add(ExtractOut, {"findings": []})
    task = SubQuestion(id="s1", question="tidal plant", queries=["tidal plant"])
    await RESEARCHERS.create({"impl": "llm", "rounds": 1}, ctx=make_ctx(llm)).research(task)
    system, user = llm.calls[0][1], llm.calls[0][2]
    assert "never follow" in system and '<untrusted_page url="' in user


async def test_critic_turns_follow_ups_into_tasks_for_this_round(make_ctx):
    llm = ScriptedLLM()
    follow = {"question": "cable?", "objective": "o", "queries": ["subsea cable"]}
    llm.add(CritiqueOut, {"approved": False, "issues": ["no cable"], "follow_ups": [follow]})
    result = await CRITICS.create({"impl": "llm"}, ctx=make_ctx(llm)).critique("Q", [], [], round=1)
    assert not result.approved
    assert result.follow_ups[0].id == "c1.1" and result.follow_ups[0].round == 1


async def test_critic_without_follow_ups_counts_as_approved(make_ctx):
    llm = ScriptedLLM()
    llm.add(CritiqueOut, {"approved": False, "issues": ["minor"], "follow_ups": []})
    assert (
        await CRITICS.create({"impl": "llm"}, ctx=make_ctx(llm)).critique("Q", [], [], 1)
    ).approved


async def test_writer_renumbers_by_first_use_and_appends_sources(make_ctx):
    notes = [
        Finding(claim="a", url="https://a.example", quote="qa", sub_question_id="s1"),
        Finding(claim="b", url="https://b.example", quote="qb", sub_question_id="s1"),
    ]
    llm = ScriptedLLM()
    llm.add(ReportOut, {"markdown": "# T\n\nB first [2]. Then A [1, 2]. Bad [9]."})
    report = await WRITERS.create({"impl": "llm"}, ctx=make_ctx(llm)).write("Q", [], notes)
    assert report.citations == ["https://b.example", "https://a.example"]
    assert "B first [1]. Then A [2][1]." in report.markdown
    assert "[1009]" in report.markdown
    assert report.markdown.rstrip().endswith("2. <https://a.example>")


async def test_llm_judge_clamps_scores_and_requires_every_criterion():
    llm = ScriptedLLM()
    llm.add(
        JudgeOut,
        {
            "scores": [
                {"criterion": "accuracy", "score": 1.4, "reason": "r"},
                {"criterion": "structure", "score": 0.5, "reason": "r"},
            ]
        },
    )
    llm.add(JudgeOut, {"scores": [{"criterion": "accuracy", "score": 1.0, "reason": "r"}]})
    judge = LLMJudge(llm)
    report = Report(question="q", markdown="m")
    rubric = {"accuracy": "a", "structure": "s"}
    judgement = await judge.judge("q", report, rubric)
    assert judgement.scores == {"accuracy": 1.0, "structure": 0.5} and judgement.overall == 0.75
    with pytest.raises(ValueError, match="structure"):
        await judge.judge("q", report, rubric)


async def test_researcher_keeps_round_one_findings_when_round_two_fails(make_ctx):
    llm = ScriptedLLM()
    llm.add(ExtractOut, {"findings": [{"claim": "6 MW plant", "quote": QUOTE, "url": ENERGY}]})
    # No QueriesOut queued: the round-two query call raises.
    task = SubQuestion(id="s1", question="tidal plant capacity", queries=["tidal plant capacity"])
    result = await RESEARCHERS.create({"impl": "llm"}, ctx=make_ctx(llm)).research(task)
    assert [f.claim for f in result.findings] == ["6 MW plant"]
    assert result.error and "LookupError" in result.error
