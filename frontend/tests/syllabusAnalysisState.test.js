import assert from "node:assert/strict";
import test from "node:test";
import {
  analyzeButtonLabel,
  analysisFailureMessage,
  canAnalyzeSyllabus,
  requestMessage,
  runningSyllabusKey,
  syllabusStatusMessage,
} from "../src/pages/syllabusAnalysisState.js";

test("status polling tracks only syllabi currently running in the background", () => {
  assert.equal(runningSyllabusKey([
    { id: 3, analysis_status: "running" },
    { id: 4, analysis_status: "failed" },
    { id: 5, analysis_status: "completed" },
  ]), "3");
  assert.equal(runningSyllabusKey([
    { id: 3, analysis_status: "completed" },
    { id: 4, analysis_status: "failed" },
  ]), "");
});

test("failed analysis remains retryable after local text extraction", () => {
  const syllabus = {
    text_available: true,
    status: "processed",
    analysis_status: "failed",
    analysis_error: "provider_network_error",
  };
  assert.equal(canAnalyzeSyllabus(syllabus), true);
  assert.equal(analyzeButtonLabel(syllabus), "Retry Gemini analysis");
  assert.match(syllabusStatusMessage(syllabus), /server couldn't reach Gemini/);
});

test("upload, extraction, running, and completed states have distinct copy", () => {
  assert.match(syllabusStatusMessage({ status: "uploaded", text_available: false }), /uploaded/i);
  assert.match(syllabusStatusMessage({ status: "processing", text_available: false }), /Extracting text/);
  assert.match(syllabusStatusMessage({ status: "processed", text_available: true, analysis_status: "running" }), /background/);
  assert.match(syllabusStatusMessage({ status: "processed", text_available: true, analysis_status: "completed" }), /complete/);
});

test("safe transient diagnostics include a provider retry delay without exposing raw errors", () => {
  const message = requestMessage({
    response: {
      status: 503,
      data: { data: { error_code: "provider_transient_http_error", retry_after_seconds: 12 } },
    },
  }, "analyze the syllabus");
  assert.match(message, /Gemini is temporarily unavailable/);
  assert.match(message, /12 seconds/);
  assert.equal(analysisFailureMessage("provider_network_error").includes("Error:"), false);
});
