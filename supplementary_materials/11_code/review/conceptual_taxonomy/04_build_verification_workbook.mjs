#!/usr/bin/env node

import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { FileBlob, SpreadsheetFile, Workbook } from "@oai/artifact-tool";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const projectRoot = path.resolve(scriptDir, "../..");
const manifestPath = path.join(scriptDir, "work/conceptual_taxonomy_manifest.json");
const normalizedPath = path.join(scriptDir, "results/conceptual_taxonomy_normalized.json");
const templatePath = path.join(projectRoot, "outputs/conceptual_taxonomy_2026-11-24/conceptual_taxonomy_workbook.xlsx");
const outputDir = process.env.CONCEPTUAL_TAXONOMY_OUTPUT_DIR
  ? path.resolve(process.env.CONCEPTUAL_TAXONOMY_OUTPUT_DIR)
  : path.join(projectRoot, "outputs/conceptual_taxonomy_automation_2026-11-24");
const outputPath = process.env.CONCEPTUAL_TAXONOMY_OUTPUT_PATH
  ? path.resolve(process.env.CONCEPTUAL_TAXONOMY_OUTPUT_PATH)
  : path.join(outputDir, "conceptual_taxonomy_verification.xlsx");
const previewDir = path.join(outputDir, "previews");
const selectionPath = process.env.CONCEPTUAL_TAXONOMY_SELECTION_PATH
  ? path.resolve(process.env.CONCEPTUAL_TAXONOMY_SELECTION_PATH)
  : null;

const manifest = JSON.parse(await fs.readFile(manifestPath, "utf8"));
let records;
let modelStatus;
try {
  records = JSON.parse(await fs.readFile(normalizedPath, "utf8"));
  modelStatus = "Model results loaded";
} catch {
  records = manifest.map((row) => ({ ...row, review_priority: "awaiting_model_output" }));
  modelStatus = "Awaiting collected and normalised model results";
}
let selection = null;
let selectionById = new Map();
if (selectionPath) {
  selection = JSON.parse(await fs.readFile(selectionPath, "utf8"));
  selectionById = new Map(selection.map((row) => [row.candidate_id, row]));
  records = records.filter((row) => selectionById.has(row.candidate_id));
  if (records.length !== selection.length) {
    throw new Error(`Selection contains ${selection.length} IDs but ${records.length} matched model results.`);
  }
} else if (records.length !== 311) {
  throw new Error(`Expected 311 records; found ${records.length}.`);
}

const existingHuman = new Map();
try {
  const existing = await SpreadsheetFile.importXlsx(await FileBlob.load(outputPath));
  const sheet = existing.worksheets.getItem("Review queue");
  const values = sheet.getUsedRange().values;
  const headers = values[3] ?? [];
  const index = new Map(headers.map((value, position) => [value, position]));
  const humanFields = [
    "reviewer", "overall_agreement", "evidence_verified",
    "corrected_context_type", "corrected_age_representation_form",
    "corrected_conceptual_case_type", "corrected_paper_position_on_age",
    "corrected_correct_output_relationship", "corrected_justification_basis",
    "corrected_age_relevance", "corrected_primary_risk_if_preserved",
    "corrected_primary_risk_if_removed", "corrected_provisional_conceptual_category",
    "corrected_practical_recommendation", "corrected_evidence_span",
    "corrected_evidence_location", "reviewer_confidence", "reviewer_notes",
    "review_status",
  ];
  for (const row of values.slice(4)) {
    const candidateId = row[index.get("candidate_id")];
    if (!candidateId) continue;
    const saved = {};
    for (const field of humanFields) {
      const position = index.get(field);
      saved[field] = position === undefined ? "" : (row[position] ?? "");
    }
    existingHuman.set(candidateId, saved);
  }
} catch {
  // First build: there is no prior human verification to preserve.
}

let templateCodebookValues = [];
try {
  const template = await SpreadsheetFile.importXlsx(await FileBlob.load(templatePath));
  templateCodebookValues = template.worksheets.getItem("Codebook").getUsedRange().values;
} catch {
  templateCodebookValues = [
    ["Conceptual taxonomy codebook"],
    ["Run the main conceptual workbook builder if the full codebook is unavailable."],
  ];
}

const workbook = Workbook.create();
const summary = workbook.worksheets.add("Summary");
const review = workbook.worksheets.add("Review queue");
const evidenceSheet = workbook.worksheets.add("Evidence");
const selectionSheet = selection ? workbook.worksheets.add("Selection audit") : null;
const codebook = workbook.worksheets.add("Codebook");
for (const sheet of workbook.worksheets.items) sheet.showGridLines = false;

const font = "Arial";
const dark = "#18324A";
const teal = "#2F7D78";
const orange = "#D86B4B";
const paleBlue = "#EAF1F4";
const paleYellow = "#FFF4CC";
const paleGray = "#EEF1F2";
const paleRed = "#FCE3DC";
const muted = "#5F7380";

function safeCellValue(value) {
  if (typeof value !== "string") return value;
  return value
    .normalize("NFKC")
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, "")
    .replace(/[\uFFFE\uFFFF]/g, "")
    .replace(/[\uD800-\uDFFF]/g, "");
}

function compactEvidence(row) {
  const items = Array.isArray(row.model_evidence) ? row.model_evidence.slice(0, 2) : [];
  if (!items.length) return "";
  return items.map((item, index) => {
    const supports = Array.isArray(item.supports) ? item.supports.join(", ") : "";
    return `${index + 1}. [${supports}] \"${item.quote ?? ""}\" (${item.location ?? ""})`;
  }).join("\n").slice(0, 1200);
}

const options = {
  context_type: ["clinical", "biomedical_nonclinical", "general_nlp", "education", "employment", "social_media", "public_policy", "other", "mixed", "unclear"],
  age_representation_form: ["exact_or_continuous", "threshold", "ordered_bands", "binary", "life_stage_label", "inferred_or_proxy", "mixed", "unspecified", "unclear"],
  conceptual_case_type: ["bias_or_disparity_audit", "stereotype_or_representation_analysis", "attribute_inference_or_probing", "removal_or_invariance_intervention", "age_conditioned_personalisation", "age_relevant_task_or_decision", "discrimination_detection", "mixed", "unclear"],
  paper_position_on_age: ["preserve_for_task", "preserve_for_measurement_or_audit", "remove_or_suppress", "conditionally_use_when_relevant", "compare_or_audit_without_recommendation", "detect_or_prevent_discrimination", "unclear"],
  correct_output_relationship: ["not_applicable_measurement_or_audit", "age_is_target_or_evaluation_reference", "should_be_age_invariant", "may_legitimately_vary", "must_vary_explicit_rule", "subjective_or_population_conditioned", "paper_does_not_specify", "unclear"],
  justification_basis: ["research_measurement_objective", "explicit_task_or_policy_rule", "clinical_or_domain_evidence", "subjective_or_population_modeling_rationale", "normative_fairness_or_antidiscrimination_argument", "privacy_or_data_protection_argument", "empirical_disparity_or_performance_evidence", "empirical_correlation_only", "combined_basis", "no_justification", "unclear"],
  age_relevance: ["target_or_evaluation_reference", "directly_task_relevant", "conditionally_relevant", "subjective_perspective_or_personalisation", "protected_attribute_for_audit", "stereotype_or_identity_target", "private_attribute_to_protect", "defensible_proxy", "questionable_proxy", "irrelevant_to_correct_output", "unclear"],
  primary_risk_if_preserved: ["no_clear_preservation_risk", "unjustified_differential_treatment", "stereotyping_or_representational_harm", "proxy_discrimination", "historical_inequality_reproduction", "privacy_or_attribute_leakage", "overpersonalisation_or_age_essentialism", "unclear"],
  primary_risk_if_removed: ["no_clear_removal_risk", "prevents_bias_measurement_or_audit", "prevents_discrimination_detection", "loss_of_task_relevant_information", "incorrect_rule_application", "reduced_clinical_or_domain_validity", "loss_of_personalisation_or_perspective_modeling", "safety_risk", "unclear"],
  provisional_conceptual_category: ["measurement_audit_or_detection_use", "justified_sensitivity", "conditionally_justified_sensitivity", "insufficiently_justified_sensitivity", "justified_invariance", "potentially_overbroad_invariance", "privacy_motivated_removal", "contestable_tradeoff", "insufficient_evidence"],
  practical_recommendation: ["retain_for_audit_or_measurement", "preserve_for_task", "conditionally_preserve", "mitigate_or_remove", "replace_with_more_direct_variable", "separate_audit_from_deployment_use", "no_recommendation", "unclear"],
};

// Summary
summary.getRange("A2:H2").merge();
summary.getRange("A2").values = [[selection ? "Conceptual taxonomy human-validation sample" : "Conceptual taxonomy model-assisted verification"]];
summary.getRange("A2:H2").format.font = { name: font, size: 16, bold: true, color: dark };
summary.getRange("A3:H3").merge();
summary.getRange("A3").values = [[modelStatus]];
summary.getRange("A3:H3").format = { font: { name: font, size: 10, italic: true, color: muted } };
summary.getRange("A5:B5").values = [["Review metric", "Count"]];
summary.getRange("A5:B5").format = { fill: dark, font: { name: font, size: 10, bold: true, color: "#FFFFFF" }, horizontalAlignment: "center" };
summary.getRange("A6:A14").values = [
  [selection ? "Validation sample" : "Frozen corpus"], ["Full-text priority"], ["Standard review"], ["Rapid verification"],
  ["Review complete"], ["Needs discussion"], ["Not started"],
  ["Evidence not fully verified"], ["Any correction or disagreement"],
];
summary.getRange("B6").values = [[records.length]];
const summaryDataLastRow = records.length + 4;
summary.getRange("B7:B14").formulas = [
  [`=COUNTIFS('Review queue'!$G$5:$G$${summaryDataLastRow},"full_text_priority")`],
  [`=COUNTIFS('Review queue'!$G$5:$G$${summaryDataLastRow},"standard_review")`],
  [`=COUNTIFS('Review queue'!$G$5:$G$${summaryDataLastRow},"rapid_verification")`],
  [`=COUNTIFS('Review queue'!$AR$5:$AR$${summaryDataLastRow},"complete")`],
  [`=COUNTIFS('Review queue'!$AR$5:$AR$${summaryDataLastRow},"needs_discussion")`],
  [`=COUNTIFS('Review queue'!$AR$5:$AR$${summaryDataLastRow},"not_started")`],
  [`=COUNTIFS('Review queue'!$AB$5:$AB$${summaryDataLastRow},"<>yes")`],
  [`=COUNTIFS('Review queue'!$AA$5:$AA$${summaryDataLastRow},"partially_agree")+COUNTIFS('Review queue'!$AA$5:$AA$${summaryDataLastRow},"disagree")+COUNTIFS('Review queue'!$AA$5:$AA$${summaryDataLastRow},"uncertain")`],
];
summary.getRange("A6:B14").format = { font: { name: font, size: 10, color: dark }, verticalAlignment: "center" };
summary.getRange("B6:B14").format.numberFormat = "#,##0";
summary.getRange("D5:H5").merge();
summary.getRange("D5").values = [["Verification protocol"]];
summary.getRange("D5:H5").format = { fill: teal, font: { name: font, size: 10, bold: true, color: "#FFFFFF" } };
const protocol = [
  selection
    ? "1. Review all sampled records. The Selection audit sheet explains why every paper was included."
    : "1. Start with full_text_priority records, then standard_review and rapid_verification.",
  "2. Use the Evidence sheet to check every quotation against the paper before accepting the model coding.",
  "3. Use fully_agree only when every model field and its evidence are acceptable.",
  "4. Enter only changed values in corrected_* columns; blank correction cells accept the model proposal.",
  "5. Mark complete only after evidence, corrections, confidence and notes have been considered.",
  "6. Measurement papers do not require a deployed-system claim; use the measurement/audit codes where appropriate.",
];
protocol.forEach((text, index) => {
  const row = 6 + index;
  summary.getRange(`D${row}:H${row}`).merge();
  summary.getRange(`D${row}`).values = [[text]];
});
summary.getRange("D6:H11").format = { font: { name: font, size: 10, color: dark }, wrapText: true, verticalAlignment: "top" };
summary.getRange("A:A").format.columnWidth = 34;
summary.getRange("B:B").format.columnWidth = 14;
summary.getRange("C:C").format.columnWidth = 3;
summary.getRange("D:H").format.columnWidth = 22;
summary.getRange("6:11").format.rowHeight = 28;

// Review queue
review.getRange("A2:BE2").merge();
review.getRange("A2").values = [["Conceptual taxonomy verification queue"]];
review.getRange("A2:BE2").format.font = { name: font, size: 16, bold: true, color: dark };
review.getRange("A3:BE3").merge();
review.getRange("A3").values = [["Blue columns contain model proposals; yellow columns are the human verification record; grey columns calculate the final value by using a correction when supplied and otherwise retaining the model proposal."]];
review.getRange("A3:BE3").format = { font: { name: font, size: 10, italic: true, color: muted }, wrapText: true };

const headers = [
  "candidate_id", "title", "year", "source", "existing_primary_role", "existing_secondary_roles", "review_priority",
  "model_context_type", "model_age_representation_form", "model_conceptual_case_type", "model_paper_position_on_age", "model_correct_output_relationship", "model_justification_basis", "model_age_relevance", "model_primary_risk_if_preserved", "model_primary_risk_if_removed", "model_provisional_conceptual_category", "model_practical_recommendation", "model_evidence", "model_evidence_locations", "model_confidence", "model_confidence_rationale", "model_uncertainty_notes", "automated_evidence_status", "automated_flags",
  "reviewer", "overall_agreement", "evidence_verified", "corrected_context_type", "corrected_age_representation_form", "corrected_conceptual_case_type", "corrected_paper_position_on_age", "corrected_correct_output_relationship", "corrected_justification_basis", "corrected_age_relevance", "corrected_primary_risk_if_preserved", "corrected_primary_risk_if_removed", "corrected_provisional_conceptual_category", "corrected_practical_recommendation", "corrected_evidence_span", "corrected_evidence_location", "reviewer_confidence", "reviewer_notes", "review_status",
  "final_context_type", "final_age_representation_form", "final_conceptual_case_type", "final_paper_position_on_age", "final_correct_output_relationship", "final_justification_basis", "final_age_relevance", "final_primary_risk_if_preserved", "final_primary_risk_if_removed", "final_provisional_conceptual_category", "final_practical_recommendation", "markdown_path", "pdf_path",
];
review.getRange("A4:BE4").values = [headers];
review.getRange("A4:BE4").format = { fill: dark, font: { name: font, size: 9, bold: true, color: "#FFFFFF" }, horizontalAlignment: "center", verticalAlignment: "center", wrapText: true, borders: { preset: "all", style: "thin", color: "#FFFFFF" } };

const modelKeys = [
  "context_type", "age_representation_form", "conceptual_case_type", "paper_position_on_age",
  "correct_output_relationship", "justification_basis", "age_relevance",
  "primary_risk_if_preserved", "primary_risk_if_removed",
  "provisional_conceptual_category", "practical_recommendation",
];
const dataRows = records.map((row) => {
  const saved = existingHuman.get(row.candidate_id) ?? {};
  const values = [
    row.candidate_id, row.title, Number(row.year) || row.year, row.source,
    row.existing_primary_role, row.existing_secondary_roles || "none", row.review_priority,
    ...modelKeys.map((field) => row[field] ?? ""),
    compactEvidence(row), row.model_evidence_locations ?? "",
    row.model_confidence ?? "", row.model_confidence_rationale ?? "",
    row.model_uncertainty_notes ?? "", row.automated_evidence_status ?? "",
    row.automated_flags_text ?? "",
    saved.reviewer ?? "", saved.overall_agreement ?? "", saved.evidence_verified ?? "",
    saved.corrected_context_type ?? "", saved.corrected_age_representation_form ?? "",
    saved.corrected_conceptual_case_type ?? "", saved.corrected_paper_position_on_age ?? "",
    saved.corrected_correct_output_relationship ?? "", saved.corrected_justification_basis ?? "",
    saved.corrected_age_relevance ?? "", saved.corrected_primary_risk_if_preserved ?? "",
    saved.corrected_primary_risk_if_removed ?? "", saved.corrected_provisional_conceptual_category ?? "",
    saved.corrected_practical_recommendation ?? "", saved.corrected_evidence_span ?? "",
    saved.corrected_evidence_location ?? "", saved.reviewer_confidence ?? "",
    saved.reviewer_notes ?? "", saved.review_status || "not_started",
    ...Array(11).fill(""), row.markdown_path, row.pdf_path,
  ].map(safeCellValue);
  return values;
});
review.getRange(`A5:BE${dataRows.length + 4}`).values = dataRows;
const lastRow = dataRows.length + 4;

// Final values: corrected field when present, otherwise model field.
const finalMappings = [
  ["AS", "AC", "H"], ["AT", "AD", "I"], ["AU", "AE", "J"],
  ["AV", "AF", "K"], ["AW", "AG", "L"], ["AX", "AH", "M"],
  ["AY", "AI", "N"], ["AZ", "AJ", "O"], ["BA", "AK", "P"],
  ["BB", "AL", "Q"], ["BC", "AM", "R"],
];
for (const [finalCol, correctionCol, modelCol] of finalMappings) {
  review.getRange(`${finalCol}5`).formulas = [[`=IF($${correctionCol}5<>"",$${correctionCol}5,$${modelCol}5)`]];
  review.getRange(`${finalCol}5:${finalCol}${lastRow}`).fillDown();
}

review.getRange(`A5:G${lastRow}`).format = { fill: "#F5F7F8", font: { name: font, size: 9, color: dark }, verticalAlignment: "top" };
review.getRange(`H5:Y${lastRow}`).format = { fill: paleBlue, font: { name: font, size: 9, color: dark }, verticalAlignment: "top" };
review.getRange(`Z5:AR${lastRow}`).format = { fill: paleYellow, font: { name: font, size: 9, color: dark }, verticalAlignment: "top" };
review.getRange(`AS5:BC${lastRow}`).format = { fill: paleGray, font: { name: font, size: 9, color: dark }, verticalAlignment: "top" };
review.getRange(`BD5:BE${lastRow}`).format = { fill: "#F5F7F8", font: { name: font, size: 8, color: muted }, verticalAlignment: "top" };
review.getRange(`A5:BE${lastRow}`).format.wrapText = true;
review.getRange(`5:${lastRow}`).format.rowHeight = 82;
review.getRange("4:4").format.rowHeight = 54;
review.freezePanes.freezeRows(4);
review.freezePanes.freezeColumns(2);

const widths = {
  A: 14, B: 44, C: 9, D: 14, E: 29, F: 31, G: 20,
  H: 20, I: 24, J: 30, K: 31, L: 32, M: 34, N: 31, O: 33, P: 34, Q: 34, R: 34,
  S: 68, T: 31, U: 14, V: 40, W: 40, X: 22, Y: 45,
  Z: 14, AA: 20, AB: 18, AC: 23, AD: 27, AE: 32, AF: 33, AG: 34, AH: 36, AI: 33,
  AJ: 35, AK: 35, AL: 36, AM: 36, AN: 55, AO: 31, AP: 18, AQ: 42, AR: 20,
  AS: 23, AT: 27, AU: 32, AV: 33, AW: 34, AX: 36, AY: 33, AZ: 35, BA: 35, BB: 36, BC: 36,
  BD: 45, BE: 45,
};
for (const [column, width] of Object.entries(widths)) review.getRange(`${column}:${column}`).format.columnWidth = width;

review.getRange(`G5:G${lastRow}`).dataValidation = { rule: { type: "list", values: ["full_text_priority", "standard_review", "rapid_verification", "awaiting_model_output"] } };
review.getRange(`AA5:AA${lastRow}`).dataValidation = { rule: { type: "list", values: ["fully_agree", "partially_agree", "disagree", "uncertain"] } };
review.getRange(`AB5:AB${lastRow}`).dataValidation = { rule: { type: "list", values: ["yes", "partly", "no", "unclear"] } };
review.getRange(`AP5:AP${lastRow}`).dataValidation = { rule: { type: "list", values: ["high", "medium", "low"] } };
review.getRange(`AR5:AR${lastRow}`).dataValidation = { rule: { type: "list", values: ["not_started", "in_progress", "complete", "needs_discussion"] } };
const correctionColumns = ["AC", "AD", "AE", "AF", "AG", "AH", "AI", "AJ", "AK", "AL", "AM"];
modelKeys.forEach((field, index) => {
  review.getRange(`${correctionColumns[index]}5:${correctionColumns[index]}${lastRow}`).dataValidation = { rule: { type: "list", values: options[field] } };
});

review.getRange(`G5:G${lastRow}`).conditionalFormats.add("containsText", { text: "full_text_priority", format: { fill: paleRed, font: { bold: true, color: "#9C3D2B" } } });
review.getRange(`Y5:Y${lastRow}`).conditionalFormats.add("notContainsText", { text: "none", format: { fill: paleRed, font: { color: "#9C3D2B" } } });
review.getRange(`AR5:AR${lastRow}`).conditionalFormats.add("containsText", { text: "complete", format: { fill: "#DDEFE5", font: { bold: true, color: "#1E6A42" } } });
review.getRange(`AR5:AR${lastRow}`).conditionalFormats.add("containsText", { text: "needs_discussion", format: { fill: paleRed, font: { bold: true, color: "#9C3D2B" } } });
// Keep this as a plain review grid. The Artifact Tool XLSX exporter can fail
// when a native table coexists with long evidence text across this many rows.
// Reapply semantic fills after validation and conditional formatting.
review.getRange(`H5:Y${lastRow}`).format.fill = paleBlue;
review.getRange(`Z5:AR${lastRow}`).format.fill = paleYellow;
review.getRange(`AS5:BC${lastRow}`).format.fill = paleGray;

// Full model evidence: one item per row avoids oversized cells and makes each
// quotation independently verifiable.
evidenceSheet.getRange("A2:H2").merge();
evidenceSheet.getRange("A2").values = [["Model evidence verification"]];
evidenceSheet.getRange("A2:H2").format.font = { name: font, size: 16, bold: true, color: dark };
evidenceSheet.getRange("A3:H3").merge();
evidenceSheet.getRange("A3").values = [["Each row is one model-supplied evidence item. Quote status records the automated verbatim check against the stored Markdown; human verification remains required."]];
evidenceSheet.getRange("A3:H3").format = { font: { name: font, size: 10, italic: true, color: muted }, wrapText: true };
const evidenceHeaders = ["candidate_id", "title", "evidence_item", "supports", "quote", "location", "interpretation", "automated_quote_status"];
evidenceSheet.getRange("A4:H4").values = [evidenceHeaders];
evidenceSheet.getRange("A4:H4").format = { fill: dark, font: { name: font, size: 10, bold: true, color: "#FFFFFF" }, horizontalAlignment: "center", verticalAlignment: "center", wrapText: true, borders: { preset: "all", style: "thin", color: "#FFFFFF" } };
const evidenceRows = [];
for (const row of records) {
  const items = Array.isArray(row.model_evidence) ? row.model_evidence : [];
  items.forEach((item, index) => {
    evidenceRows.push([
      row.candidate_id,
      row.title,
      index + 1,
      Array.isArray(item.supports) ? item.supports.join("; ") : "",
      item.quote ?? "",
      item.location ?? "",
      item.interpretation ?? "",
      item._automated_quote_status ?? "not_checked",
    ].map(safeCellValue));
  });
}
if (evidenceRows.length) {
  evidenceSheet.getRange(`A5:H${evidenceRows.length + 4}`).values = evidenceRows;
  evidenceSheet.getRange(`A5:H${evidenceRows.length + 4}`).format = { font: { name: font, size: 9, color: dark }, wrapText: true, verticalAlignment: "top" };
  evidenceSheet.getRange(`A5:H${evidenceRows.length + 4}`).format.rowHeight = 68;
  evidenceSheet.getRange(`H5:H${evidenceRows.length + 4}`).conditionalFormats.add("containsText", { text: "not_found", format: { fill: paleRed, font: { bold: true, color: "#9C3D2B" } } });
  evidenceSheet.getRange(`H5:H${evidenceRows.length + 4}`).conditionalFormats.add("containsText", { text: "near_verbatim_match", format: { fill: paleYellow, font: { bold: true, color: "#7F6000" } } });
}
evidenceSheet.getRange("A:A").format.columnWidth = 14;
evidenceSheet.getRange("B:B").format.columnWidth = 44;
evidenceSheet.getRange("C:C").format.columnWidth = 13;
evidenceSheet.getRange("D:D").format.columnWidth = 42;
evidenceSheet.getRange("E:E").format.columnWidth = 62;
evidenceSheet.getRange("F:F").format.columnWidth = 32;
evidenceSheet.getRange("G:G").format.columnWidth = 52;
evidenceSheet.getRange("H:H").format.columnWidth = 22;
evidenceSheet.getRange("4:4").format.rowHeight = 38;
evidenceSheet.freezePanes.freezeRows(4);
evidenceSheet.freezePanes.freezeColumns(2);

if (selectionSheet) {
  selectionSheet.getRange("A2:G2").merge();
  selectionSheet.getRange("A2").values = [["Validation sample selection audit"]];
  selectionSheet.getRange("A2:G2").format.font = { name: font, size: 16, bold: true, color: dark };
  selectionSheet.getRange("A3:G3").merge();
  selectionSheet.getRange("A3").values = [["The sample retains 39 of the original 40 purposive papers and adds every logical-consistency, low-confidence, and rare-category case. One redundant common-category paper was removed to keep the workload at 60."]];
  selectionSheet.getRange("A3:G3").format = { font: { name: font, size: 10, italic: true, color: muted }, wrapText: true };
  const selectionHeaders = ["candidate_id", "title", "selection_reason", "model_category", "model_confidence", "logical_consistency_flags", "review_priority"];
  selectionSheet.getRange("A5:G5").values = [selectionHeaders];
  selectionSheet.getRange("A5:G5").format = { fill: dark, font: { name: font, size: 10, bold: true, color: "#FFFFFF" }, horizontalAlignment: "center", verticalAlignment: "center", wrapText: true, borders: { preset: "all", style: "thin", color: "#FFFFFF" } };
  const rowsById = new Map(records.map((row) => [row.candidate_id, row]));
  const selectionRows = selection.map((item) => {
    const row = rowsById.get(item.candidate_id) ?? {};
    return [
      item.candidate_id,
      item.title ?? row.title ?? "",
      item.selection_reason_text ?? "",
      item.model_category ?? row.provisional_conceptual_category ?? "",
      item.model_confidence ?? row.model_confidence ?? "",
      Array.isArray(item.logical_consistency_flags) ? item.logical_consistency_flags.join("; ") : "",
      row.review_priority ?? "",
    ].map(safeCellValue);
  });
  selectionSheet.getRange(`A6:G${selectionRows.length + 5}`).values = selectionRows;
  selectionSheet.getRange(`A6:G${selectionRows.length + 5}`).format = { font: { name: font, size: 9, color: dark }, wrapText: true, verticalAlignment: "top" };
  selectionSheet.getRange(`6:${selectionRows.length + 5}`).format.rowHeight = 54;
  selectionSheet.getRange("A:A").format.columnWidth = 14;
  selectionSheet.getRange("B:B").format.columnWidth = 48;
  selectionSheet.getRange("C:C").format.columnWidth = 64;
  selectionSheet.getRange("D:D").format.columnWidth = 38;
  selectionSheet.getRange("E:E").format.columnWidth = 17;
  selectionSheet.getRange("F:F").format.columnWidth = 54;
  selectionSheet.getRange("G:G").format.columnWidth = 20;
  selectionSheet.getRange("3:3").format.rowHeight = 40;
  selectionSheet.getRange("5:5").format.rowHeight = 38;
  selectionSheet.freezePanes.freezeRows(5);
  selectionSheet.freezePanes.freezeColumns(2);
}

// Codebook copied from the frozen conceptual-development workbook.
codebook.getRangeByIndexes(1, 0, templateCodebookValues.length, Math.max(...templateCodebookValues.map((row) => row.length))).values = templateCodebookValues;
const codebookLastRow = templateCodebookValues.length + 1;
codebook.getRange(`A2:E${codebookLastRow}`).format = { font: { name: font, size: 9, color: dark }, wrapText: true, verticalAlignment: "top" };
codebook.getRange("A:A").format.columnWidth = 30;
codebook.getRange("B:B").format.columnWidth = 36;
codebook.getRange("C:E").format.columnWidth = 56;
codebook.getRange("2:2").format.font = { name: font, size: 16, bold: true, color: dark };
codebook.getRange("A5:E5").format = { fill: dark, font: { name: font, size: 10, bold: true, color: "#FFFFFF" }, horizontalAlignment: "center", verticalAlignment: "center", wrapText: true };
codebook.getRange("3:3").format.rowHeight = 42;
codebook.getRange("5:5").format.rowHeight = 36;
codebook.getRange(`A6:E${codebookLastRow}`).format.rowHeight = 68;
codebook.freezePanes.freezeRows(5);

workbook.recalculate();
const checks = [];
for (const [sheetName, range] of [
  ["Summary", "A1:H16"],
  ["Review queue", "A1:BE9"],
  ["Evidence", "A1:H12"],
  ...(selection ? [["Selection audit", "A1:G12"]] : []),
  ["Codebook", "A1:E20"],
]) {
  checks.push(await workbook.inspect({ kind: "table", sheetId: sheetName, range, tableMaxRows: 12, tableMaxCols: 57, maxChars: 6000 }));
}
const errors = await workbook.inspect({
  kind: "match",
  searchTerm: "#REF!|#DIV/0!|#VALUE!|#NAME\\?|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!",
  options: { useRegex: true, maxResults: 100 },
  maxChars: 3000,
});

await fs.mkdir(previewDir, { recursive: true });
for (const [sheetName, range, fileName] of [
  ["Summary", "A1:H16", "summary.png"],
  ["Review queue", "H1:R9", "review_queue_model.png"],
  ["Review queue", "Z1:AR9", "review_queue_human.png"],
  ["Evidence", "A1:H12", "evidence.png"],
  ...(selection ? [["Selection audit", "A1:G12", "selection_audit.png"]] : []),
  ["Codebook", "A1:E20", "codebook.png"],
]) {
  const image = await workbook.render({ sheetName, range, scale: 1, format: "png" });
  await fs.writeFile(path.join(previewDir, fileName), new Uint8Array(await image.arrayBuffer()));
}

const output = await SpreadsheetFile.exportXlsx(workbook);
await output.save(outputPath);
console.log(JSON.stringify({ outputPath, records: records.length, modelStatus, inspections: checks.length, formulaErrors: errors.ndjson }, null, 2));
