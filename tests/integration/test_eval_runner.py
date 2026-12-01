import pytest

from researchkit.config import Settings, load_config
from researchkit.core.registry import JUDGES
from researchkit.evals.dataset import load_questions, load_rubric
from researchkit.evals.runner import evaluate

pytestmark = pytest.mark.anyio


class _BrokenJudge:
    async def judge(self, question, report, rubric):
        raise ValueError("judge reply missed a criterion")


JUDGES.register("broken_for_test")(lambda params, **_: _BrokenJudge())


async def test_a_judge_failure_becomes_a_row_error(tmp_path):
    config = load_config("configs/systems/multi.yaml", ["judge.impl=broken_for_test"])
    questions = load_questions("evals/toy_questions.jsonl")[:2]
    rows, summary = await evaluate(
        config, questions, load_rubric("evals/rubric.yaml"), tmp_path, Settings(_env_file=None)
    )
    assert len(rows) == 2 and all(r.overall is None for r in rows)
    assert all(any(e.startswith("judge: ValueError") for e in r.errors) for r in rows)
    assert summary["overall"] is None and summary["runs_with_errors"] == 2
