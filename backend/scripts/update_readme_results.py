"""Rewrite the README held-out results table from docs/evaluation.md.

Usage:
    python -m scripts.update_readme_results
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVAL_PATH = ROOT / "docs" / "evaluation.md"
README_PATH = ROOT / "README.md"

_TX_ROW = re.compile(
    r"^\| (rules|combined) \| ([0-9.]+|n/a) \| ([0-9.]+|n/a) \| ([0-9.]+|n/a) \| "
    r"([0-9.]+|n/a) \| \d+ \| \d+ \| \d+ \|$"
)
_EP_ROW = re.compile(r"^\| (rules|combined) \| ([0-9.]+|n/a) \| (\d+) \| (\d+) \|$")
_HEADER = re.compile(
    r"Held-out window: days \d+\+ \((\d+) transactions, (\d+) fraud, \d+ normal, "
    r"(\d+) episodes\)\."
)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def parse_evaluation(markdown: str) -> dict[str, str]:
    header = _HEADER.search(markdown)
    if header is None:
        raise ValueError("evaluation.md is missing the held-out header")
    tx: dict[str, tuple[str, str, str, str]] = {}
    ep: dict[str, str] = {}
    section = ""
    for line in markdown.splitlines():
        if line.startswith("## "):
            section = line
            continue
        if section == "## Transaction-level":
            match = _TX_ROW.match(line)
            if match:
                tx[match.group(1)] = (
                    match.group(2),
                    match.group(3),
                    match.group(4),
                    match.group(5),
                )
        elif section == "## Episode-level recall":
            match = _EP_ROW.match(line)
            if match:
                ep[match.group(1)] = match.group(2)
    if set(tx) != {"rules", "combined"} or set(ep) != {"rules", "combined"}:
        raise ValueError("evaluation.md is missing rules or combined rows")
    return {
        "transactions": header.group(1),
        "fraud": header.group(2),
        "episodes": header.group(3),
        "rules_p": tx["rules"][0],
        "rules_r": tx["rules"][1],
        "rules_f1": tx["rules"][2],
        "rules_fpr": tx["rules"][3],
        "rules_ep": ep["rules"],
        "combined_p": tx["combined"][0],
        "combined_r": tx["combined"][1],
        "combined_f1": tx["combined"][2],
        "combined_fpr": tx["combined"][3],
        "combined_ep": ep["combined"],
    }


def render_results_block(values: dict[str, str]) -> str:
    return (
        "Held-out window: days 22–30 of a 30-day, 200-account dataset "
        f"({values['transactions']} transactions, {values['fraud']} fraud, "
        f"{values['episodes']} episodes). Medium alert threshold: risk ≥ 40.\n"
        "\n"
        "| mode | precision | recall | F1 | FPR (normals) | episode recall |\n"
        "| --- | ---: | ---: | ---: | ---: | ---: |\n"
        f"| rules | {values['rules_p']} | {values['rules_r']} | {values['rules_f1']} | "
        f"{values['rules_fpr']} | {values['rules_ep']} |\n"
        f"| combined | {values['combined_p']} | {values['combined_r']} | "
        f"{values['combined_f1']} | {values['combined_fpr']} | {values['combined_ep']} |\n"
    )


def update_readme(readme: str, values: dict[str, str]) -> str:
    pattern = re.compile(
        r"Held-out window: days 22–30 of a 30-day, 200-account dataset "
        r"\(\d+ transactions, \d+ fraud, \d+ episodes\)\. Medium alert threshold: risk ≥ 40\.\n"
        r"\n"
        r"\| mode \| precision \| recall \| F1 \| FPR \(normals\) \| episode recall \|\n"
        r"\| --- \| ---: \| ---: \| ---: \| ---: \| ---: \|\n"
        r"\| rules \| [0-9.]+ \| [0-9.]+ \| [0-9.]+ \| [0-9.]+ \| [0-9.]+ \|\n"
        r"\| combined \| [0-9.]+ \| [0-9.]+ \| [0-9.]+ \| [0-9.]+ \| [0-9.]+ \|\n"
    )
    replacement = render_results_block(values)
    updated, count = pattern.subn(replacement, readme, count=1)
    if count != 1:
        raise ValueError("README.md results table was not found")
    return updated


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Update README results from evaluation.md")
    parser.add_argument("--evaluation", type=Path, default=EVAL_PATH)
    parser.add_argument("--readme", type=Path, default=README_PATH)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    values = parse_evaluation(_read(args.evaluation))
    updated = update_readme(_read(args.readme), values)
    args.readme.write_text(updated, encoding="utf-8")
    print(f"updated {args.readme}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
