import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import EmptyState from "../components/EmptyState";
import { subjectsAPI, syllabusAPI, topicBanksAPI } from "../services/api";

function syllabusStatusMessage(syllabus) {
  if (!syllabus.text_available) {
    const errorMessage = syllabus.error_message || "";
    if (/tesseract/i.test(errorMessage)) {
      return "Image text extraction is waiting for Tesseract OCR. Install Tesseract on the computer running Flask, add the folder containing tesseract.exe to PATH, restart Flask, then choose Retry text extraction.";
    }
    if (syllabus.status === "processing") {
      return "Text extraction did not finish. You can retry local extraction.";
    }
    if (syllabus.status === "failed") {
      return `Text extraction failed: ${errorMessage || "Check the file and try extracting again."}`;
    }
    return errorMessage
      ? `Text extraction is pending: ${errorMessage}`
      : "Text extraction is pending. Retry local extraction when the required parser is available.";
  }

  if (syllabus.analysis_status === "running") {
    return "Syllabus analysis is in progress.";
  }
  if (syllabus.analysis_status === "failed") {
    return `Analysis failed: ${syllabus.analysis_error || "The syllabus could not be analyzed."} You can retry analysis.`;
  }
  if (syllabus.analysis_status === "completed") {
    return "Analysis is complete. View the saved units and topics.";
  }
  return "Text is ready. Gemini analysis will start only when you click Analyze with Gemini.";
}

function MySyllabus() {
  const [searchParams] = useSearchParams();
  const [subjects, setSubjects] = useState([]);
  const [syllabi, setSyllabi] = useState([]);
  const [selectedSubjectId, setSelectedSubjectId] = useState(
    searchParams.get("subjectId") || ""
  );
  const [inputMode, setInputMode] = useState("file");
  const [file, setFile] = useState(null);
  const [plainText, setPlainText] = useState("");
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [extractedText, setExtractedText] = useState("");
  const [analysisResult, setAnalysisResult] = useState(null);
  const [analyzingId, setAnalyzingId] = useState(null);
  const [extractingId, setExtractingId] = useState(null);
  const [generatingBankId, setGeneratingBankId] = useState(null);

  useEffect(() => {
    let active = true;
    Promise.all([subjectsAPI.getAll(), syllabusAPI.list()])
      .then(([subjectResponse, syllabusResponse]) => {
        if (!active) return;
        const subjectRows = subjectResponse.data.data;
        setSubjects(subjectRows);
        setSyllabi(syllabusResponse.data.data);
        const requestedSubjectId = searchParams.get("subjectId");
        if (requestedSubjectId && subjectRows.some((item) => String(item.id) === requestedSubjectId)) {
          setSelectedSubjectId(requestedSubjectId);
        } else if (subjectRows.length && !selectedSubjectId) {
          setSelectedSubjectId(String(subjectRows[0].id));
        }
      })
      .catch((requestError) => {
        if (active) {
          setError(
            requestError.response?.data?.message ||
              "Unable to load your subjects and syllabi."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [searchParams, selectedSubjectId]);

  async function refreshSyllabi() {
    const response = await syllabusAPI.list();
    setSyllabi(response.data.data);
    const subjectResponse = await subjectsAPI.getAll();
    setSubjects(subjectResponse.data.data);
  }

  async function handleUpload(event) {
    event.preventDefault();
    setError("");
    setNotice("");
    setExtractedText("");

    if (!selectedSubjectId) {
      setError("Choose a subject before uploading.");
      return;
    }
    if (inputMode === "file" && !file) {
      setError("Choose a syllabus file to upload.");
      return;
    }
    if (inputMode === "text" && !plainText.trim()) {
      setError("Enter syllabus text to upload.");
      return;
    }

    const formData = new FormData();
    if (inputMode === "file") {
      formData.append("file", file);
    } else {
      formData.append("text", plainText);
    }

    setUploading(true);
    setUploadProgress(0);
    try {
      const response = await syllabusAPI.upload(
        selectedSubjectId,
        formData,
        (progressEvent) => {
          if (progressEvent.total) {
            setUploadProgress(
              Math.round((progressEvent.loaded * 100) / progressEvent.total)
            );
          }
        }
      );
      setNotice(response.data.message);
      setExtractedText(response.data.data.extracted_text || "");
      setFile(null);
      setPlainText("");
      await refreshSyllabi();
    } catch (requestError) {
      setError(
        requestError.response?.data?.message ||
          "The syllabus could not be uploaded. Check your connection and try again."
      );
    } finally {
      setUploading(false);
    }
  }

  async function handleDelete(syllabusId) {
    setError("");
    setNotice("");
    try {
      const response = await syllabusAPI.delete(syllabusId);
      setNotice(response.data.message);
      await refreshSyllabi();
    } catch (requestError) {
      setError(
        requestError.response?.data?.message ||
          "The syllabus could not be deleted."
      );
    }
  }

  async function handleAnalyze(syllabusId) {
    setError("");
    setNotice("");
    setAnalyzingId(syllabusId);
    try {
      const response = await syllabusAPI.analyze(syllabusId);
      const units = response.data.data.units || [];
      setAnalysisResult({ syllabusId, units });
      setNotice(response.data.message);
      await refreshSyllabi();
    } catch (requestError) {
      setError(
        requestError.response?.data?.message ||
          "Syllabus analysis could not be started."
      );
    } finally {
      setAnalyzingId(null);
    }
  }

  async function handleRetryExtraction(syllabusId) {
    setError("");
    setNotice("");
    setExtractingId(syllabusId);
    try {
      const response = await syllabusAPI.extract(syllabusId);
      setNotice(response.data.message);
      await refreshSyllabi();
    } catch (requestError) {
      setError(
        requestError.response?.data?.message ||
          "Local text extraction could not be completed. Check the file parser and try again."
      );
      try {
        await refreshSyllabi();
      } catch {
        // Keep the extraction error visible even if refreshing the list fails.
      }
    } finally {
      setExtractingId(null);
    }
  }

  async function handleViewUnits(syllabusId) {
    setError("");
    try {
      const response = await syllabusAPI.units(syllabusId);
      setAnalysisResult({ syllabusId, units: response.data.data.units || [] });
    } catch (requestError) {
      setError(requestError.response?.data?.message || "Unable to load extracted units.");
    }
  }

  async function handleGenerateBank(topicBankId) {
    setError("");
    setNotice("");
    setGeneratingBankId(topicBankId);
    try {
      const response = await topicBanksAPI.generate(topicBankId);
      setNotice(response.data.message);
    } catch (requestError) {
      setError(requestError.response?.data?.message || "Question generation is unavailable.");
    } finally {
      setGeneratingBankId(null);
      if (analysisResult) {
        await handleViewUnits(analysisResult.syllabusId);
      }
    }
  }

  if (loading) {
    return <div className="auth-checking" role="status">Loading syllabus data...</div>;
  }

  return (
    <>
      <div className="page-title">
        <div>
          <span className="eyebrow">MY SYLLABUS</span>
          <h1>Your syllabus. Your starting point.</h1>
          <p>Upload a subject syllabus. Files are stored privately with your account.</p>
        </div>
      </div>

      {error && <p className="auth-error" role="alert">{error}</p>}
      {notice && <p className="success-message" role="status">{notice}</p>}

      <section className="syllabus-workspace">
        <form className="syllabus-form" onSubmit={handleUpload}>
          <span className="eyebrow">NEW SYLLABUS</span>
          <h2>Choose a subject</h2>
          <label htmlFor="syllabus-subject">Subject</label>
          <select
            id="syllabus-subject"
            value={selectedSubjectId}
            onChange={(event) => setSelectedSubjectId(event.target.value)}
            required
          >
            {subjects.map((subject) => (
              <option key={subject.id} value={subject.id}>{subject.name}</option>
            ))}
          </select>

          <div className="input-mode" role="group" aria-label="Syllabus input method">
            <button type="button" className={inputMode === "file" ? "selected" : ""} onClick={() => setInputMode("file")}>Upload file</button>
            <button type="button" className={inputMode === "text" ? "selected" : ""} onClick={() => setInputMode("text")}>Paste text</button>
          </div>

          {inputMode === "file" ? (
            <label className="syllabus-file-input">
              <span>{file?.name || "Choose PDF, DOCX, TXT, JPG, JPEG, or PNG"}</span>
              <small>Maximum size 10 MB</small>
              <input
                type="file"
                accept=".pdf,.docx,.txt,.jpg,.jpeg,.png"
                onChange={(event) => setFile(event.target.files?.[0] || null)}
              />
            </label>
          ) : (
            <label htmlFor="syllabus-text">
              Syllabus text
              <textarea
                id="syllabus-text"
                rows="8"
                maxLength={10485760}
                value={plainText}
                onChange={(event) => setPlainText(event.target.value)}
                placeholder="Paste syllabus content here"
              />
            </label>
          )}

          {uploading && (
            <div className="upload-progress" role="progressbar" aria-valuenow={uploadProgress} aria-valuemin="0" aria-valuemax="100">
              <div style={{ width: `${uploadProgress}%` }} />
              <span>{uploadProgress}%</span>
            </div>
          )}

          <button className="main-btn" type="submit" disabled={uploading || subjects.length === 0}>
            {uploading ? "Uploading and extracting..." : "Upload syllabus"}
          </button>
          <p className="syllabus-processing-note">
            Text extraction runs locally. PNG/JPG files need Tesseract OCR installed on the computer running Flask, with tesseract.exe available on PATH. Gemini runs only after you click Analyze.
          </p>
        </form>

        <section className="syllabus-list" aria-labelledby="syllabi-heading">
          <div className="section-header">
            <div>
              <h2 id="syllabi-heading">Your uploaded syllabi</h2>
              <p>{syllabi.length} saved for your account</p>
            </div>
          </div>
          {syllabi.length === 0 ? (
            <EmptyState
              title="No syllabus uploaded"
              description="Your syllabus list is empty. Choose a subject and upload a file or paste text to begin."
            />
          ) : (
            <div className="syllabus-record-list">
              {syllabi.map((syllabus) => (
                <article className="syllabus-record" key={syllabus.id}>
                  <div>
                    <strong>{syllabus.file_name}</strong>
                    <span>{syllabus.subject?.name || "Subject"} · file {syllabus.status} · analysis {syllabus.analysis_status}</span>
                    <p className="syllabus-state-message" role="status">{syllabusStatusMessage(syllabus)}</p>
                  </div>
                  <div className="syllabus-record-actions">
                    {syllabus.analysis_status === "completed" ? (
                      <button type="button" className="outline-btn" onClick={() => handleViewUnits(syllabus.id)}>View units</button>
                    ) : (
                      <>
                        {!syllabus.text_available && (
                          <button
                            type="button"
                            className="outline-btn"
                            disabled={extractingId === syllabus.id}
                            onClick={() => handleRetryExtraction(syllabus.id)}
                          >
                            {extractingId === syllabus.id ? "Extracting locally..." : "Retry text extraction"}
                          </button>
                        )}
                        <button
                          type="button"
                          className="outline-btn"
                          disabled={!syllabus.text_available || syllabus.status !== "processed" || analyzingId === syllabus.id || syllabus.analysis_status === "running"}
                          onClick={() => handleAnalyze(syllabus.id)}
                        >
                          {analyzingId === syllabus.id || syllabus.analysis_status === "running"
                            ? "Analyzing..."
                            : syllabus.analysis_status === "failed"
                              ? "Retry Gemini analysis"
                              : syllabus.text_available
                                ? "Analyze with Gemini"
                                : "Waiting for extracted text"}
                        </button>
                      </>
                    )}
                    <button type="button" className="outline-btn" onClick={() => handleDelete(syllabus.id)}>Delete</button>
                  </div>
                </article>
              ))}
            </div>
          )}
        </section>
      </section>

      {extractedText && (
        <section className="extracted-text-panel">
          <h2>Extracted text preview</h2>
          <pre>{extractedText}</pre>
          <p>Unit and topic analysis will be added in a later phase.</p>
        </section>
      )}

      {analysisResult && (
        <section className="extracted-text-panel">
          <h2>Extracted units and topics</h2>
          {analysisResult.units.length === 0 ? (
            <EmptyState title="No units detected" description="No unit or topic records were returned for this syllabus." />
          ) : (
            <div className="extracted-unit-list">
              {analysisResult.units.map((unit) => (
                <article className="extracted-unit" key={unit.id || unit.unit_no}>
                  <div className="section-header">
                    <div>
                      <span className="eyebrow">UNIT {unit.unit_no}</span>
                      <h3>{unit.title}</h3>
                    </div>
                    <span>{unit.has_coding ? "Coding" : "Theory"}</span>
                  </div>
                  <ul>
                    {unit.topics.map((topic) => (
                      <li key={topic.id || topic.name}>
                        <span>{topic.name}</span>
                        <small>{topic.bank_status} · {topic.generated_count}/{topic.target_count}</small>
                        {topic.needs_revision && <span className="needs-revision-label">Needs Revision</span>}
                        {topic.bank_status === "paused" && (
                          <small role="status">
                            Generation paused: {topic.bank_status_message || "waiting for the Gemini quota window or provider rate limit to clear."}
                          </small>
                        )}
                        {topic.bank_status !== "ready" && (
                          <button
                            className="outline-btn"
                            type="button"
                            disabled={generatingBankId === topic.topic_bank_id}
                            onClick={() => handleGenerateBank(topic.topic_bank_id)}
                          >
                            {generatingBankId === topic.topic_bank_id ? "Queued..." : "Generate question bank"}
                          </button>
                        )}
                      </li>
                    ))}
                  </ul>
                  <p>{unit.levels.length} level stages created from this real unit.</p>
                </article>
              ))}
            </div>
          )}
        </section>
      )}
    </>
  );
}

export default MySyllabus;
