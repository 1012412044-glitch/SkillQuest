export function canAnalyzeSyllabus(syllabus) {
  return syllabus?.text_available === true && syllabus.status === "processed";
}

export function runningSyllabusKey(syllabi) {
  return syllabi
    .filter((syllabus) => syllabus.analysis_status === "running")
    .map((syllabus) => syllabus.id)
    .join(",");
}

export function analysisFailureMessage(code, retryAfterSeconds) {
  const retryNote = Number.isFinite(Number(retryAfterSeconds)) && Number(retryAfterSeconds) > 0
    ? ` Try again in about ${Math.ceil(Number(retryAfterSeconds))} seconds.`
    : " Please retry shortly.";

  switch (code) {
    case "provider_network_error":
      return "The server couldn't reach Gemini. Your syllabus is saved; check the server's outbound network connection, then retry.";
    case "provider_timeout":
      return "Gemini didn't respond before the request timed out. Your syllabus is saved; you can retry the analysis.";
    case "provider_transient_http_error":
      return `Gemini is temporarily unavailable. Your syllabus is saved;${retryNote}`;
    case "provider_rate_limited":
      return `Gemini is rate-limiting requests. Your syllabus is saved;${retryNote}`;
    case "provider_concurrency_limit":
      return "Another AI task is using Gemini. Your syllabus is saved; retry shortly.";
    case "application_daily_request_budget_exhausted":
    case "application_daily_token_budget_exhausted":
      return "The application's daily AI request budget is exhausted. Your syllabus is saved; retry after the limit resets.";
    case "invalid_analysis_response":
    case "provider_invalid_response":
      return "Gemini returned a response SkillQuest couldn't use. Your syllabus is saved; you can retry the analysis.";
    case "analysis_result_save_failure":
      return "SkillQuest couldn't save the analysis result. Your syllabus is still saved; you can retry.";
    case "gemini_not_configured":
    case "client_configuration_error":
    case "provider_request_or_configuration_error":
      return "Gemini needs configuration attention. Your syllabus is saved; please contact the app administrator.";
    case "syllabus_input_too_large":
      return "This syllabus is too large to analyze in one request. Upload a smaller or focused document.";
    case "analysis_worker_start_failure":
      return "Analysis couldn't be started. Your syllabus is saved; please retry.";
    default:
      return null;
  }
}

export function syllabusStatusMessage(syllabus) {
  if (syllabus.text_available !== true) {
    if (syllabus.status === "processing") return "Extracting text from syllabus…";
    if (syllabus.status === "failed") return "We couldn't read this file. Try a text-based PDF, DOCX, or TXT file.";
    return "Syllabus uploaded. Text extraction is not ready yet.";
  }

  if (syllabus.analysis_status === "running") {
    return "Analysis is queued or running in the background. Its status will update automatically.";
  }
  if (syllabus.analysis_status === "failed") {
    return analysisFailureMessage(syllabus.analysis_error) || "Analysis couldn't be completed. Your upload is saved; you can retry.";
  }
  if (syllabus.analysis_status === "completed") {
    return "Analysis is complete. View the saved units and topics.";
  }
  return "Ready to analyze.";
}

export function analyzeButtonLabel(syllabus, busy = false) {
  if (busy || syllabus?.analysis_status === "running") return "Analyzing…";
  if (syllabus?.analysis_status === "failed") return "Retry Gemini analysis";
  return "Analyze with Gemini";
}

export function requestMessage(requestError, action) {
  const status = requestError.response?.status;
  if (status === 401) return "Your session has expired. Sign in again and retry.";
  if (
    action === "upload the syllabus" &&
    (requestError.code === "ECONNABORTED" || requestError.code === "ETIMEDOUT" || !requestError.response)
  ) {
    return "We couldn't confirm whether the upload finished. Refresh your syllabus list before trying again to avoid a duplicate.";
  }

  if (action === "analyze the syllabus") {
    const responseData = requestError.response?.data?.data;
    const mapped = analysisFailureMessage(
      responseData?.error_code || responseData?.analysis_error,
      responseData?.retry_after_seconds,
    );
    if (mapped) return mapped;
  }

  if (requestError.code === "ECONNABORTED" || requestError.code === "ETIMEDOUT") {
    return "This request is taking longer than expected. Your syllabus remains saved; its status will update automatically.";
  }
  if (requestError.code === "ERR_NETWORK" || !requestError.response) {
    return `We couldn't connect to SkillQuest to ${action}. Your saved syllabus is unchanged; check your connection and retry.`;
  }
  if (status === 409 && action === "analyze the syllabus") {
    return "This syllabus is still being prepared. Its status will update automatically.";
  }
  if (status === 429 && action === "analyze the syllabus") {
    return "The shared application AI request budget is exhausted for today. Your upload is saved; analysis can be retried after the UTC day resets.";
  }
  if (status === 503) return "Syllabus analysis is temporarily unavailable. Your upload is saved; please retry shortly.";
  if (status === 502 || status >= 500) return `We couldn't ${action} right now. Your saved syllabus is unchanged; please retry.`;
  return requestError.response?.data?.message || `We couldn't ${action}. Please try again.`;
}
