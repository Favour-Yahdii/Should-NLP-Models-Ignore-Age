#!/usr/bin/env python3
"""Compare full-corpus and ACL Anthology-only demographic-axis results."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FULL = (
    ROOT
    / "code_data_wider/age352_pipeline/final_frozen/wider_recalculated/"
    "final_axis_analysis.json"
)
DEFAULT_ACL = (
    ROOT / "code_data_wider/reporting/acl_only_sensitivity/acl_axis_analysis.json"
)
DEFAULT_OUTPUT_DIR = ROOT / "code_data_wider/reporting/acl_only_sensitivity"
AXES = ["age", "race_ethnicity", "gender_sex"]
LABELS = {
    "age": "Age",
    "race_ethnicity": "Race/ethnicity",
    "gender_sex": "Gender/sex",
}


def keyed(items: list[dict]) -> dict[str, dict]:
    return {item["axis"]: item for item in items}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", type=Path, default=DEFAULT_FULL)
    parser.add_argument("--acl", type=Path, default=DEFAULT_ACL)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    full = json.loads(args.full.read_text(encoding="utf-8"))
    acl = json.loads(args.acl.read_text(encoding="utf-8"))
    full_m = keyed(full["mentioned"]["axis_summary"])
    acl_m = keyed(acl["mentioned"]["axis_summary"])
    full_t = keyed(full["tested"]["axis_summary"])
    acl_t = keyed(acl["tested"]["axis_summary"])

    rows = []
    for axis in AXES:
        rows.append(
            {
                "axis": axis,
                "label": LABELS[axis],
                "full_mention_percent": full_m[axis]["percent"],
                "acl_mention_percent": acl_m[axis]["percent"],
                "mention_difference_pp": (
                    acl_m[axis]["percent"] - full_m[axis]["percent"]
                ),
                "full_tested_percent": full_t[axis]["percent"],
                "acl_tested_percent": acl_t[axis]["percent"],
                "tested_difference_pp": (
                    acl_t[axis]["percent"] - full_t[axis]["percent"]
                ),
            }
        )

    gaps = {
        "mention_age_vs_race_full_pp": full_m["race_ethnicity"]["percent"]
        - full_m["age"]["percent"],
        "mention_age_vs_race_acl_pp": acl_m["race_ethnicity"]["percent"]
        - acl_m["age"]["percent"],
        "mention_age_vs_gender_full_pp": full_m["gender_sex"]["percent"]
        - full_m["age"]["percent"],
        "mention_age_vs_gender_acl_pp": acl_m["gender_sex"]["percent"]
        - acl_m["age"]["percent"],
        "tested_age_vs_race_full_pp": full_t["race_ethnicity"]["percent"]
        - full_t["age"]["percent"],
        "tested_age_vs_race_acl_pp": acl_t["race_ethnicity"]["percent"]
        - acl_t["age"]["percent"],
        "tested_age_vs_gender_full_pp": full_t["gender_sex"]["percent"]
        - full_t["age"]["percent"],
        "tested_age_vs_gender_acl_pp": acl_t["gender_sex"]["percent"]
        - acl_t["age"]["percent"],
    }

    output = {
        "full_corpus_n": full["total_eligible_papers"],
        "full_axis_denominator": full["axis_analysis_denominator"],
        "acl_corpus_n": acl["total_eligible_papers"],
        "acl_axis_denominator": acl["axis_analysis_denominator"],
        "non_acl_corpus_n": full["total_eligible_papers"]
        - acl["total_eligible_papers"],
        "axis_comparison": rows,
        "gaps": gaps,
        "interpretation": (
            "The ACL Anthology-only analysis preserves the ordering and nearly the "
            "same age-versus-race and age-versus-gender gaps as the complete corpus. "
            "The headline result is therefore not attributable to the non-ACL sources."
        ),
    }

    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / "acl_vs_full_comparison.json"
    md_path = args.output_dir / "acl_vs_full_comparison.md"
    tex_path = args.output_dir / "acl_vs_full_comparison_table.tex"
    json_path.write_text(json.dumps(output, indent=2), encoding="utf-8")

    md = [
        "# ACL Anthology-only sensitivity analysis",
        "",
        f"Full corpus: N = {output['full_corpus_n']:,}; axis-specified n = {output['full_axis_denominator']:,}.",
        f"ACL Anthology only: N = {output['acl_corpus_n']:,}; axis-specified n = {output['acl_axis_denominator']:,}.",
        f"Non-ACL records omitted: n = {output['non_acl_corpus_n']:,}.",
        "",
        "| Axis | Mention: full | Mention: ACL | Difference (pp) | Tested: full | Tested: ACL | Difference (pp) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        md.append(
            f"| {row['label']} | {row['full_mention_percent']:.2f}% | "
            f"{row['acl_mention_percent']:.2f}% | {row['mention_difference_pp']:+.2f} | "
            f"{row['full_tested_percent']:.2f}% | {row['acl_tested_percent']:.2f}% | "
            f"{row['tested_difference_pp']:+.2f} |"
        )
    md.extend(
        [
            "",
            "## Gap comparison",
            "",
            f"- Mention, race minus age: {gaps['mention_age_vs_race_full_pp']:.2f} pp full; {gaps['mention_age_vs_race_acl_pp']:.2f} pp ACL-only.",
            f"- Mention, gender minus age: {gaps['mention_age_vs_gender_full_pp']:.2f} pp full; {gaps['mention_age_vs_gender_acl_pp']:.2f} pp ACL-only.",
            f"- Tested, race minus age: {gaps['tested_age_vs_race_full_pp']:.2f} pp full; {gaps['tested_age_vs_race_acl_pp']:.2f} pp ACL-only.",
            f"- Tested, gender minus age: {gaps['tested_age_vs_gender_full_pp']:.2f} pp full; {gaps['tested_age_vs_gender_acl_pp']:.2f} pp ACL-only.",
            "",
            "## Interpretation",
            "",
            output["interpretation"],
            "",
            "The ACL-only omnibus and pairwise tests remain statistically significant; see `acl_axis_analysis.txt` for the complete test results.",
        ]
    )
    md_path.write_text("\n".join(md) + "\n", encoding="utf-8")

    tex = [
        r"\begin{table}[t]",
        r"\centering",
        r"\small",
        r"\caption{Sensitivity analysis comparing the complete and ACL Anthology-only wider corpora. Differences are ACL-only minus complete-corpus percentage points.}",
        r"\label{tab:acl_sensitivity}",
        r"\begin{tabular}{lrrrrrr}",
        r"\hline",
        r" & \multicolumn{3}{c}{\textbf{Mentioned (\%)}} & \multicolumn{3}{c}{\textbf{Tested (\%)}} \\",
        r"\textbf{Axis} & \textbf{Full} & \textbf{ACL} & $\boldsymbol{\Delta}$ \textbf{pp} & \textbf{Full} & \textbf{ACL} & $\boldsymbol{\Delta}$ \textbf{pp} \\",
        r"\hline",
    ]
    for row in rows:
        label = row["label"].replace("Race/ethnicity", "Race/ethnicity")
        tex.append(
            f"{label} & {row['full_mention_percent']:.2f} & "
            f"{row['acl_mention_percent']:.2f} & {row['mention_difference_pp']:+.2f} & "
            f"{row['full_tested_percent']:.2f} & {row['acl_tested_percent']:.2f} & "
            f"{row['tested_difference_pp']:+.2f} " + r"\\"
        )
    tex.extend([r"\hline", r"\end{tabular}", r"\end{table}"])
    tex_path.write_text("\n".join(tex) + "\n", encoding="utf-8")

    print("\n".join(md))
    print(f"JSON:  {json_path}")
    print(f"Markdown: {md_path}")
    print(f"LaTeX: {tex_path}")


if __name__ == "__main__":
    main()
