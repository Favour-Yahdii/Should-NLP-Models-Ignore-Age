#!/usr/bin/env python3
"""Generate a compact PRISMA-ScR-adapted flow diagram for the manuscript."""

from pathlib import Path
import textwrap

import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, Rectangle


ROOT = Path(__file__).resolve().parent


def main() -> None:
    fig, ax = plt.subplots(figsize=(12.0, 8.0))
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    navy = "#274C5E"
    text_colour = "#172B35"
    main_fill = "#F7F9FA"
    source_fill = "#E8F1F5"
    exclusion_fill = "#FBF2EE"
    final_fill = "#DDECF2"
    stage_fill = "#D4E5EC"

    boxes: dict[str, tuple[float, float, float, float]] = {}

    def box(key: str, x: float, y: float, w: float, h: float, label: str,
            *, fill: str = main_fill, fontsize: float = 8.2,
            weight: str = "normal") -> None:
        boxes[key] = (x, y, w, h)
        ax.add_patch(Rectangle((x, y), w, h, linewidth=1.15,
                               edgecolor=navy, facecolor=fill))
        wrap_width = max(24, int(w * 112))
        wrapped = "\n".join(
            textwrap.fill(line, width=wrap_width, break_long_words=False)
            for line in label.split("\n")
        )
        ax.text(x + w / 2, y + h / 2, wrapped, ha="center", va="center",
                fontsize=fontsize, fontweight=weight, color=text_colour,
                linespacing=1.12)

    def stage(label: str, y: float, h: float) -> None:
        ax.add_patch(Rectangle((0.012, y), 0.055, h, linewidth=0,
                               facecolor=stage_fill))
        ax.text(0.0395, y + h / 2, label, rotation=90, ha="center", va="center",
                fontsize=8.3, fontweight="bold", color=navy)

    def arrow(src: str, dst: str, *, side: bool = False) -> None:
        sx, sy, sw, sh = boxes[src]
        dx, dy, dw, dh = boxes[dst]
        if side:
            start = (sx + sw, sy + sh / 2)
            end = (dx, dy + dh / 2)
        else:
            start = (sx + sw / 2, sy)
            end = (dx + dw / 2, dy + dh)
        ax.add_patch(FancyArrowPatch(start, end, arrowstyle="-|>",
                                     mutation_scale=10, linewidth=1.05,
                                     color=navy, shrinkA=2, shrinkB=2))

    def arrow_points(start: tuple[float, float], end: tuple[float, float]) -> None:
        ax.add_patch(FancyArrowPatch(start, end, arrowstyle="-|>",
                                     mutation_scale=10, linewidth=1.05,
                                     color=navy, shrinkA=2, shrinkB=2))

    stage("IDENTIFICATION", 0.825, 0.145)
    stage("SCREENING", 0.585, 0.205)
    stage("ELIGIBILITY", 0.260, 0.290)
    stage("INCLUDED", 0.025, 0.205)

    box("databases", 0.105, 0.885, 0.35, 0.085,
        "Databases and registers (n = 57,896)\nACL Anthology: 56,479; API searches: 1,417",
        fill=source_fill)
    box("other", 0.535, 0.885, 0.35, 0.085,
        "Other methods (n = 766)\nBioNLP and Clinical NLP bibliographies",
        fill=source_fill)
    box("screened", 0.185, 0.785, 0.46, 0.070,
        "Records screened by title and abstract (n = 58,604)\n"
        "Total identified: 58,662; duplicates removed before screening: 58")
    arrow("databases", "screened")
    arrow("other", "screened")

    box("unresolved", 0.185, 0.675, 0.46, 0.075,
        "Screening outcomes\nDirect inclusions: 1,705; unresolved: 172 records (166 unique reports)")
    box("screen_excluded", 0.705, 0.675, 0.265, 0.075,
        "Records excluded (n = 56,727)\nExternal audit: 200/200 confirmed ineligible",
        fill=exclusion_fill, fontsize=7.8)
    arrow("screened", "unresolved")
    arrow("unresolved", "screen_excluded", side=True)

    box("fulltext", 0.185, 0.565, 0.46, 0.075,
        "Unresolved reports sought and assessed in full text (n = 166)\nReports not retrieved: n = 0")
    box("fulltext_excluded", 0.705, 0.552, 0.265, 0.100,
        "Full-text reports excluded (n = 17)\nOutside topic/attribute scope: 15\n"
        "Non-text-primary: 1; publication status: 1",
        fill=exclusion_fill, fontsize=7.55)
    arrow("unresolved", "fulltext")
    arrow("fulltext", "fulltext_excluded", side=True)

    box("raw", 0.185, 0.455, 0.46, 0.075,
        "Included after screening and full-text resolution (n = 1,860 raw records)\n"
        "1,705 direct inclusions + 155 resolved raw records")
    box("pre_unique_removed", 0.705, 0.455, 0.265, 0.075,
        "Removed before unique full-text corpus\nWithdrawn report: 1; cross-source duplicates: 84",
        fill=exclusion_fill, fontsize=7.8)
    arrow("fulltext", "raw")
    arrow("raw", "pre_unique_removed", side=True)

    box("unique", 0.185, 0.345, 0.46, 0.075,
        "Unique reports retrieved and extracted (n = 1,775)")
    box("targeted_excluded", 0.705, 0.325, 0.265, 0.115,
        "Excluded after targeted eligibility review (n = 22)\n"
        "Outside demographic-bias, attribute, or publication scope: 20\n"
        "Non-text-primary: 2",
        fill=exclusion_fill, fontsize=7.45)
    arrow("raw", "unique")
    arrow("unique", "targeted_excluded", side=True)

    box("interim", 0.185, 0.245, 0.46, 0.065,
        "Interim wider corpus (n = 1,753)", weight="bold")
    arrow("unique", "interim")

    box("wider_path", 0.085, 0.115, 0.39, 0.090,
        "Wider-corpus finalisation\nAge-candidate scope exclusions: 37\n"
        "External validation exclusions: 6\nProvisional n = 1,716",
        fill=exclusion_fill, fontsize=7.8)
    box("age_path", 0.525, 0.115, 0.39, 0.090,
        "Age-operationalisation assessment\nCandidate pool: 352\n"
        "Outside wider scope: 37; no substantive age role: 4",
        fill=exclusion_fill, fontsize=7.8)
    arrow_points((0.415, 0.245), (0.280, 0.205))
    arrow_points((0.415, 0.245), (0.720, 0.205))

    box("final_wider", 0.085, 0.025, 0.39, 0.060,
        "Final wider corpus: n = 1,710\nAxis-specified analysis: n = 1,582",
        fill=final_fill, fontsize=8.7, weight="bold")
    box("final_age", 0.525, 0.025, 0.39, 0.060,
        "Final age-operationalisation corpus: n = 311\nNested within the wider corpus",
        fill=final_fill, fontsize=8.7, weight="bold")
    arrow("wider_path", "final_wider")
    arrow("age_path", "final_age")

    fig.tight_layout(pad=0.25)
    fig.savefig(ROOT / "prisma_flow.pdf", bbox_inches="tight")
    fig.savefig(ROOT / "prisma_flow.png", dpi=300, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    main()
