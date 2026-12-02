#!/usr/bin/env node

import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { FileBlob, SpreadsheetFile } from "@oai/artifact-tool";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const projectRoot = path.resolve(scriptDir, "../..");
const workbookPath = process.env.CONCEPTUAL_TAXONOMY_WORKBOOK_PATH
  ? path.resolve(process.env.CONCEPTUAL_TAXONOMY_WORKBOOK_PATH)
  : path.join(projectRoot, "outputs/conceptual_taxonomy_automation_2026-11-24/conceptual_taxonomy_verification.xlsx");
const resultsDir = process.env.CONCEPTUAL_TAXONOMY_RESULTS_DIR
  ? path.resolve(process.env.CONCEPTUAL_TAXONOMY_RESULTS_DIR)
  : path.join(scriptDir, "results");
const outputStem = process.env.CONCEPTUAL_TAXONOMY_OUTPUT_STEM || "conceptual_taxonomy_verified";
const jsonPath = path.join(resultsDir, `${outputStem}.json`);
const csvPath = path.join(resultsDir, `${outputStem}.csv`);

const workbook = await SpreadsheetFile.importXlsx(await FileBlob.load(workbookPath));
workbook.recalculate();
const sheet = workbook.worksheets.getItem("Review queue");
// Read a bounded explicit range. This is reliable for both XLSX and the
// macro-enabled workbook used for the completed validation sample.
const values = sheet.getRange("A4:BE1000").values;
const headers = values[0] ?? [];
const index = new Map(headers.map((header, position) => [header, position]));

const requiredHeaders = [
  "candidate_id", "reviewer", "overall_agreement", "evidence_verified",
  "reviewer_confidence", "reviewer_notes", "review_status",
  "final_context_type", "final_age_representation_form", "final_conceptual_case_type",
  "final_paper_position_on_age", "final_correct_output_relationship",
  "final_justification_basis", "final_age_relevance",
  "final_primary_risk_if_preserved", "final_primary_risk_if_removed",
  "final_provisional_conceptual_category", "final_practical_recommendation",
];
const missingHeaders = requiredHeaders.filter((header) => !index.has(header));
if (missingHeaders.length) throw new Error(`Missing workbook columns: ${missingHeaders.join(", ")}`);

const rows = values.slice(1).filter((row) => row[index.get("candidate_id")]);
const incomplete = rows.filter((row) => row[index.get("review_status")] !== "complete");
if (incomplete.length) {
  const examples = incomplete.slice(0, 10).map((row) => row[index.get("candidate_id")]);
  throw new Error(`Cannot freeze results: ${incomplete.length} records are not complete. Examples: ${examples.join(", ")}`);
}

const outputFields = [
  "candidate_id", "title", "year", "source", "review_priority", "reviewer",
  "overall_agreement", "evidence_verified", "reviewer_confidence", "reviewer_notes", "review_status",
  "final_context_type", "final_age_representation_form", "final_conceptual_case_type",
  "final_paper_position_on_age", "final_correct_output_relationship",
  "final_justification_basis", "final_age_relevance",
  "final_primary_risk_if_preserved", "final_primary_risk_if_removed",
  "final_provisional_conceptual_category", "final_practical_recommendation",
  "corrected_context_type", "corrected_age_representation_form",
  "corrected_conceptual_case_type", "corrected_paper_position_on_age",
  "corrected_correct_output_relationship", "corrected_justification_basis",
  "corrected_age_relevance", "corrected_primary_risk_if_preserved",
  "corrected_primary_risk_if_removed", "corrected_provisional_conceptual_category",
  "corrected_practical_recommendation",
  "corrected_evidence_span", "corrected_evidence_location", "model_evidence",
  "model_evidence_locations", "model_confidence", "automated_flags",
  "markdown_path", "pdf_path",
];
const verified = rows.map((row) => Object.fromEntries(outputFields.map((field) => [field, row[index.get(field)] ?? ""])));

function csvEscape(value) {
  const text = String(value ?? "");
  return /[",\n\r]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

await fs.mkdir(resultsDir, { recursive: true });
await fs.writeFile(jsonPath, JSON.stringify(verified, null, 2), "utf8");
const csv = [outputFields.join(","), ...verified.map((row) => outputFields.map((field) => csvEscape(row[field])).join(","))].join("\n") + "\n";
await fs.writeFile(csvPath, csv, "utf8");
console.log(`Exported ${verified.length} verified records.`);
console.log(jsonPath);
