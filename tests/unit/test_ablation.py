from researchkit.evals.ablation import render_table


def test_table_has_one_row_per_system_and_dashes_for_missing():
    table = render_table(
        [
            {"system": "single", "questions": 2, "overall": 0.5, "cost_usd_per_report": 0.0},
            {"system": "multi", "questions": 2, "overall": 0.75, "citation_support": None},
        ],
        "heuristic",
        "toy.jsonl",
    )
    lines = table.strip().splitlines()
    assert lines[0].startswith("Dataset: `toy.jsonl` (2 questions)")
    assert lines[-2].startswith("| single | 0.50 |") and "0.0000" in lines[-2]
    assert lines[-1].startswith("| multi | 0.75 | n/a |")
