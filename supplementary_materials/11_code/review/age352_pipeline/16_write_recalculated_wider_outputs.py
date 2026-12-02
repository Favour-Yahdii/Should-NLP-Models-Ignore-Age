#!/usr/bin/env python3
"""Write manuscript-ready wider-corpus prose and table from final statistics."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


PIPELINE_DIR = Path(__file__).resolve().parent
DEFAULT_ANALYSIS = (
    PIPELINE_DIR / "final_frozen/wider_recalculated/final_axis_analysis.json"
)
DEFAULT_OUTPUT_DIR = PIPELINE_DIR / "final_frozen/wider_recalculated"


def latex_p(value: str) -> str:
    match = re.fullmatch(r"([0-9.]+)e([+-]?[0-9]+)", value)
    if not match:
        return value
    coefficient, exponent = match.groups()
    return rf"{coefficient}\times10^{{{int(exponent)}}}"


def by_axis(items: list[dict]) -> dict[str, dict]:
    return {item["axis"]: item for item in items}


def pair(items: list[dict], second_axis: str) -> dict:
    return next(item for item in items if item["second_axis"] == second_axis)


def latex_int(value: int) -> str:
    return f"{value:,}".replace(",", r"{,}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--analysis", type=Path, default=DEFAULT_ANALYSIS)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    data = json.loads(args.analysis.read_text(encoding="utf-8"))
    n_total = data["total_eligible_papers"]
    n_axis = data["axis_analysis_denominator"]
    n_other = data["outside_focal_axis_records"]
    mentioned = by_axis(data["mentioned"]["axis_summary"])
    tested = by_axis(data["tested"]["axis_summary"])
    age_race_mention = pair(
        data["mentioned"]["pairwise_exact_mcnemar_holm"], "race_ethnicity"
    )
    age_gender_mention = pair(
        data["mentioned"]["pairwise_exact_mcnemar_holm"], "gender_sex"
    )
    age_race_tested = pair(
        data["tested"]["pairwise_exact_mcnemar_holm"], "race_ethnicity"
    )
    age_gender_tested = pair(
        data["tested"]["pairwise_exact_mcnemar_holm"], "gender_sex"
    )
    age = mentioned["age"]
    race = mentioned["race_ethnicity"]
    gender = mentioned["gender_sex"]
    age_t = tested["age"]
    race_t = tested["race_ethnicity"]
    gender_t = tested["gender_sex"]
    latent = data["latent_age_available_but_not_tested"]

    table_lines = [
        r"\begin{table*}[t]",
        r"\centering",
        r"\scriptsize",
        (
            r"\caption{Mention and testing of the three focal demographic axes in "
            rf"axis-specified papers ($N={latex_int(n_axis)}$).}}"
        ),
        r"\label{tab:axis_reporting_results}",
        r"\begin{tabular}{lrrrr}",
        r"\hline",
        r"\textbf{Axis} &",
        r"\textbf{Mentioned, $n$ (\%)} &",
        r"\textbf{Not mentioned, $n$ (\%)} &",
        r"\textbf{Tested, $n$} &",
        r"\textbf{Tested among mentioned (\%)} \\",
        r"\hline",
    ]
    for axis, label in [
        ("age", "Age"),
        ("race_ethnicity", "Race/ethnicity"),
        ("gender_sex", "Gender/sex"),
    ]:
        m = mentioned[axis]
        t = tested[axis]
        among_mentioned = 100 * t["count"] / m["count"]
        table_lines.extend(
            [
                f"{label} &",
                f"{latex_int(m['count'])} ({m['percent']:.2f}) &",
                f"{latex_int(m['absent_count'])} ({m['absent_percent']:.2f}) &",
                f"{latex_int(t['count'])} &",
                f"{among_mentioned:.2f} " + r"\\",
            ]
        )
    table_lines.extend([r"\hline", r"\end{tabular}", r"\end{table*}"])

    q_mention = data["mentioned"]["omnibus"]
    q_tested = data["tested"]["omnibus"]
    prose = rf"""\subsection{{Wider-Corpus Reporting Results}}
All {n_total:,} papers in the final wider corpus made at least one substantive demographic-bias claim following human adjudication. A total of {n_other} papers ({100*n_other/n_total:.2f}\%) named none of the three focal demographic axes but named at least one other coded group axis. The remaining {n_axis:,} papers formed the denominator for the cross-axis reporting analysis.

Age was explicitly mentioned in {age['count']:,} of {n_axis:,} papers ({age['percent']:.2f}\%) and was not mentioned in {age['absent_count']:,} ({age['absent_percent']:.2f}\%). Race/ethnicity was mentioned in {race['count']:,} papers ({race['percent']:.2f}\%) and not mentioned in {race['absent_count']:,} ({race['absent_percent']:.2f}\%). Gender/sex was mentioned in {gender['count']:,} papers ({gender['percent']:.2f}\%) and not mentioned in {gender['absent_count']:,} ({gender['absent_percent']:.2f}\%). The age non-mention rate was therefore {age['absent_percent']-race['absent_percent']:.2f} percentage points higher than that for race/ethnicity and {age['absent_percent']-gender['absent_percent']:.2f} percentage points higher than that for gender/sex.

Mention rates differed significantly across the three paired axes (\(Q(2)={q_mention['statistic']:.2f},\ p={latex_p(q_mention['p_value'])}\)). Race/ethnicity but not age was mentioned in {age_race_mention['second_only']} papers, compared with {age_race_mention['first_only']} papers mentioning age but not race/ethnicity (exact and Holm-adjusted \(p={latex_p(age_race_mention['exact_p_value'])}\)). Gender/sex but not age was mentioned in {age_gender_mention['second_only']} papers, compared with {age_gender_mention['first_only']} mentioning age but not gender/sex (exact \(p={latex_p(age_gender_mention['exact_p_value'])}\); Holm-adjusted \(p={latex_p(age_gender_mention['holm_adjusted_p_value'])}\)).

Age was tested in {age_t['count']:,} of the {age['count']:,} papers mentioning it ({100*age_t['count']/age['count']:.2f}\%), compared with {race_t['count']:,} of {race['count']:,} race/ethnicity mentions ({100*race_t['count']/race['count']:.2f}\%) and {gender_t['count']:,} of {gender['count']:,} gender/sex mentions ({100*gender_t['count']/gender['count']:.2f}\%). Relative to the complete axis-specified denominator, age was tested in {age_t['percent']:.2f}\% of papers, race/ethnicity in {race_t['percent']:.2f}\%, and gender/sex in {gender_t['percent']:.2f}\%. Testing rates differed significantly across the three axes (\(Q(2)={q_tested['statistic']:.2f},\ p={latex_p(q_tested['p_value'])}\)).

Race/ethnicity but not age was tested in {age_race_tested['second_only']} papers, compared with {age_race_tested['first_only']} testing age but not race/ethnicity (exact and Holm-adjusted \(p={latex_p(age_race_tested['exact_p_value'])}\)). Gender/sex but not age was tested in {age_gender_tested['second_only']} papers, compared with {age_gender_tested['first_only']} testing age but not gender/sex (exact \(p={latex_p(age_gender_tested['exact_p_value'])}\); Holm-adjusted \(p={latex_p(age_gender_tested['holm_adjusted_p_value'])}\)).

Age information was available in the dataset or study population but was not tested as a bias dimension in {latent['count']} papers, representing {latent['percent']:.2f}\% of the axis-specified corpus.
"""

    args.output_dir.mkdir(parents=True, exist_ok=True)
    table_path = args.output_dir / "axis_reporting_results_table.tex"
    prose_path = args.output_dir / "wider_corpus_results_replacement.tex"
    table_path.write_text("\n".join(table_lines) + "\n", encoding="utf-8")
    prose_path.write_text(prose, encoding="utf-8")
    print(prose)
    print(f"Table: {table_path}")
    print(f"Prose: {prose_path}")


if __name__ == "__main__":
    main()
