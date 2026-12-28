"""README results table is rewritten from evaluation.md."""

from scripts.update_readme_results import parse_evaluation, update_readme

EVAL = """# Vigil evaluation

Held-out window: days 22+ (100 transactions, 20 fraud, 80 normal, 9 episodes).

## Transaction-level

| mode | precision | recall | F1 | FPR (normals) | TP | FP | FN |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| rules | 0.900 | 0.500 | 0.643 | 0.010 | 10 | 1 | 10 |
| ml | 0.700 | 0.200 | 0.311 | 0.020 | 4 | 2 | 16 |
| combined | 0.800 | 0.600 | 0.686 | 0.030 | 12 | 3 | 8 |
| supervised | 0.990 | 0.900 | 0.943 | 0.001 | 18 | 0 | 2 |

## Episode-level recall

| mode | recall | caught | episodes |
| --- | ---: | ---: | ---: |
| rules | 0.800 | 8 | 10 |
| ml | 0.500 | 5 | 10 |
| combined | 1.000 | 10 | 10 |
| supervised | 1.000 | 10 | 10 |
"""

README = (
    "## Results\n"
    "\n"
    "Held-out window: days 22–30 of a 30-day, 200-account dataset "
    "(6233 transactions, 485 fraud, 70 episodes). Medium alert threshold: risk ≥ 40.\n"
    "\n"
    "| mode | precision | recall | F1 | FPR (normals) | episode recall |\n"
    "| --- | ---: | ---: | ---: | ---: | ---: |\n"
    "| rules | 0.948 | 0.530 | 0.680 | 0.002 | 0.914 |\n"
    "| combined | 0.867 | 0.594 | 0.705 | 0.008 | 1.000 |\n"
)


def test_parse_evaluation_reads_rules_and_combined() -> None:
    values = parse_evaluation(EVAL)
    assert values["transactions"] == "100"
    assert values["rules_p"] == "0.900"
    assert values["combined_ep"] == "1.000"


def test_update_readme_replaces_the_results_table() -> None:
    updated = update_readme(README, parse_evaluation(EVAL))
    assert "100 transactions, 20 fraud, 9 episodes" in updated
    assert "| rules | 0.900 | 0.500 | 0.643 | 0.010 | 0.800 |" in updated
    assert "| combined | 0.800 | 0.600 | 0.686 | 0.030 | 1.000 |" in updated
    assert "0.948" not in updated
