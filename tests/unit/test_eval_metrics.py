import pytest

from researchkit.core.notes import NotesStore
from researchkit.core.registry import JUDGES
from researchkit.core.schemas import Page, Report
from researchkit.evals.dataset import load_questions, load_rubric
from researchkit.evals.metrics import citation_support, compute, key_fact_recall

pytestmark = pytest.mark.anyio


def _notes():
    notes = NotesStore()
    notes.add_page(Page(url="https://a.example/1", text="The plant has a capacity of 6 megawatts."))
    notes.add_page(Page(url="https://b.example/2", text="Kelp farms need no fertiliser."))
    return notes


REPORT = Report(
    question="q",
    markdown="# q\n\n## Energy\n\n- The plant has a capacity of 6 megawatts. [1]\n- The plant is nuclear and huge. [1]\n- Kelp farms need no fertiliser. [2]\n- Uncited line.\n\n## Sources\n\n1. <https://a.example/1>\n2. <https://b.example/2>\n",
    citations=["https://a.example/1", "https://b.example/2"],
)


def test_citation_support_counts_unsupported_claims():
    cited, support = citation_support(REPORT, _notes())
    assert cited == 3
    assert support == pytest.approx(2 / 3)


def test_key_fact_recall_is_whitespace_and_case_insensitive():
    assert key_fact_recall("Capacity of 6  Megawatts", ["6 megawatts", "70 percent"]) == 0.5
    assert key_fact_recall("anything", []) is None


def test_compute_reports_validity_and_domains():
    m = compute(
        REPORT.model_copy(update={"invalid_citations": ["https://b.example/2"]}), _notes(), []
    )
    assert m.citation_validity == 0.5
    assert m.unique_domains == 2


async def test_heuristic_judge_scores_every_rubric_criterion():
    rubric = load_rubric("evals/rubric.yaml")
    judgement = await JUDGES.create({"impl": "heuristic"}).judge("plant capacity", REPORT, rubric)
    assert set(judgement.scores) == set(rubric)
    assert all(0.0 <= v <= 1.0 for v in judgement.scores.values())


def test_repo_question_set_loads_with_unique_ids():
    questions = load_questions("evals/toy_questions.jsonl")
    assert len(questions) == 12 and all(q.key_facts for q in questions)


def test_duplicate_ids_are_rejected(tmp_path):
    path = tmp_path / "q.jsonl"
    path.write_text('{"id": "a", "question": "x"}\n{"id": "a", "question": "y"}\n')
    with pytest.raises(ValueError, match="duplicate"):
        load_questions(path)


def test_every_toy_key_fact_appears_in_the_corpus(fixtures_path):
    from researchkit.tools.corpus import load_corpus

    corpus = " ".join(" ".join(p.text.lower().split()) for p in load_corpus(fixtures_path).values())
    missing = [
        (q.id, f)
        for q in load_questions("evals/toy_questions.jsonl")
        for f in q.key_facts
        if f.lower() not in corpus
    ]
    assert missing == []


def test_dangling_markers_count_against_validity_and_coverage_counts_uncited():
    report = REPORT.model_copy(
        update={
            "markdown": REPORT.markdown + "\n- An uncited claim.",
            "invalid_citations": ["[3] (no such citation)"],
        }
    )
    m = compute(report, _notes(), [])
    assert m.citation_validity == pytest.approx(2 / 3)
    assert m.citation_coverage == pytest.approx(3 / 5)
