import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import EmptyState from "../components/EmptyState";
import { subjectsAPI, syllabusAPI } from "../services/api";
import {
  analyzeButtonLabel,
  canAnalyzeSyllabus,
  requestMessage,
  runningSyllabusKey as getRunningSyllabusKey,
  syllabusStatusMessage,
} from "./syllabusAnalysisState";

function MySyllabus() {
  const navigate = useNavigate();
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
  const [noticeTone, setNoticeTone] = useState("success");
  const [analysisResult, setAnalysisResult] = useState(null);
  const [analyzingId, setAnalyzingId] = useState(null);
  const [deletingId, setDeletingId] = useState(null);
  const [viewingId, setViewingId] = useState(null);
  const runningSyllabusKey = getRunningSyllabusKey(syllabi);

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

  useEffect(() => {
    if (!runningSyllabusKey) return undefined;
    const timer = window.setInterval(() => {
      syllabusAPI.list()
        .then((response) => setSyllabi(response.data.data))
        .catch(() => {});
    }, 2500);
    return () => window.clearInterval(timer);
  }, [runningSyllabusKey]);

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
    setNoticeTone("success");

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
      const uploaded = response.data.data;
      const subjectName = subjects.find((subject) => String(subject.id) === String(selectedSubjectId))?.name || "your subject";
      const statusMessage = uploaded.status === "processed"
        ? "Ready for analysis."
        : uploaded.status === "failed"
          ? "We couldn't read this file. Try a text-based PDF, DOCX, or TXT file."
          : "Syllabus received and waiting to be read.";
      setNotice(`${uploaded.file_name} uploaded for ${subjectName}. ${statusMessage}`);
      setNoticeTone(uploaded.status === "processed" ? "success" : "pending");
      setFile(null);
      setPlainText("");
      setSyllabi((current) => [uploaded, ...current.filter((item) => item.id !== uploaded.id)]);
      try {
        await refreshSyllabi();
      } catch {
        // The server confirmed the upload; keep its returned record visible if refresh is unavailable.
      }
    } catch (requestError) {
      if (!requestError.response) {
        try {
          await refreshSyllabi();
        } catch {
          // The request result remains unknown; show guidance to check the saved list before retrying.
        }
      }
      setError(requestMessage(requestError, "upload the syllabus"));
    } finally {
      setUploading(false);
    }
  }

  async function handleDelete(syllabusId) {
    setError("");
    setNotice("");
    setNoticeTone("success");
    setDeletingId(syllabusId);
    try {
      const response = await syllabusAPI.delete(syllabusId);
      setNotice(response.data.message);
      if (analysisResult?.syllabusId === syllabusId) setAnalysisResult(null);
      await refreshSyllabi();
    } catch (requestError) {
      setError(requestMessage(requestError, "delete the syllabus"));
    } finally {
      setDeletingId(null);
    }
  }

  async function handleAnalyze(syllabusId) {
    const syllabus = syllabi.find((item) => item.id === syllabusId);
    if (
      !canAnalyzeSyllabus(syllabus) ||
      analyzingId === syllabusId ||
      syllabus.analysis_status === "running"
    ) {
      return;
    }

    setError("");
    setNotice("");
    setNoticeTone("success");
    setAnalyzingId(syllabusId);
    try {
      const response = await syllabusAPI.analyze(syllabusId);
      if (response.data.data.analysis_status === "running") {
        setNotice(response.data.message || "Analysis started. Its status will update automatically.");
        setNoticeTone("pending");
        setSyllabi((current) => current.map((item) => (
          item.id === syllabusId
            ? { ...item, analysis_status: "running", analysis_error: null }
            : item
        )));
        try {
          await refreshSyllabi();
        } catch {
          // Keep the saved row marked running so the normal status poll can retry.
        }
        return;
      }
      const units = response.data.data.units || [];
      setAnalysisResult({ syllabusId, units });
      setNotice("Syllabus analyzed successfully. Your saved units and topics are ready below.");
      try {
        await refreshSyllabi();
      } catch {
        // The saved unit response is already displayed; a list refresh can be retried later.
      }
    } catch (requestError) {
      setError(requestMessage(requestError, "analyze the syllabus"));
      try {
        await refreshSyllabi();
      } catch {
        // Preserve the analysis error while keeping the saved upload available.
      }
    } finally {
      setAnalyzingId(null);
    }
  }

  async function handleViewUnits(syllabusId) {
    setError("");
    setViewingId(syllabusId);
    try {
      const response = await syllabusAPI.units(syllabusId);
      setAnalysisResult({ syllabusId, units: response.data.data.units || [] });
    } catch (requestError) {
      setError(requestMessage(requestError, "load the saved units"));
    } finally {
      setViewingId(null);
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
          <p>Upload your syllabus to organize your learning units and topics.</p>
        </div>
      </div>

      {error && <p className="auth-error" role="alert">{error}</p>}
      {notice && (
        <p className={`success-message${noticeTone === "pending" ? " notice-pending" : ""}`} role="status">
          {notice}
        </p>
      )}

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
          <p className="syllabus-processing-note">Upload your syllabus to organize your learning units and topics.</p>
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
              {syllabi.map((syllabus) => {
                const analysisAvailable = canAnalyzeSyllabus(syllabus);
                const rowBusy = analyzingId === syllabus.id || deletingId === syllabus.id || viewingId === syllabus.id || syllabus.analysis_status === "running";

                return (
                  <article className="syllabus-record" key={syllabus.id}>
                  <div>
                    <strong>{syllabus.file_name}</strong>
                    <span>{syllabus.subject?.name || "Subject"}</span>
                    <p className="syllabus-state-message" role="status">{syllabusStatusMessage(syllabus)}</p>
                  </div>
                  <div className="syllabus-record-actions">
                    {syllabus.analysis_status === "completed" ? (
                      <button type="button" className="outline-btn" disabled={rowBusy} onClick={() => handleViewUnits(syllabus.id)}>
                        {viewingId === syllabus.id ? "Loading units…" : "View units"}
                      </button>
                    ) : (
                      <>
                        {analysisAvailable ? (
                          <button
                            type="button"
                            className="outline-btn"
                            disabled={
                              rowBusy ||
                              syllabus.analysis_status === "running"
                            }
                            onClick={() => handleAnalyze(syllabus.id)}
                          >
                            {analyzeButtonLabel(syllabus, analyzingId === syllabus.id)}
                          </button>
                        ) : (
                          <span
                            className="outline-btn analysis-waiting"
                            aria-disabled="true"
                            title="Analysis is available after text extraction is complete."
                          >
                            {syllabus.text_available === true
                              ? "Extraction needs attention"
                              : syllabus.status === "processing" ? "Reading syllabus…" : "Needs a readable file"}
                          </span>
                        )}
                      </>
                    )}
                    <button type="button" className="outline-btn" disabled={rowBusy} onClick={() => handleDelete(syllabus.id)}>
                      {deletingId === syllabus.id ? "Deleting…" : "Delete"}
                    </button>
                  </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>
      </section>

      {analysisResult && (
        <section className="extracted-text-panel unit-overview" aria-labelledby="unit-overview-heading">
          <div className="unit-overview-heading">
            <div>
              <span className="eyebrow">YOUR LEARNING MAP</span>
              <h2 id="unit-overview-heading">Choose a unit to begin</h2>
              <p>Each unit has two required 25-question sets. Score at least 36/50 combined to move forward.</p>
            </div>
            <span className="unit-count-pill">{analysisResult.units.length} {analysisResult.units.length === 1 ? "unit" : "units"}</span>
          </div>
          {analysisResult.units.length === 0 ? (
            <EmptyState title="No units detected" description="No unit or topic records were returned for this syllabus." />
          ) : (
            <div className="unit-overview-grid">
              {analysisResult.units.map((unit) => (
                <article className="unit-overview-card" key={unit.id || unit.unit_no}>
                  <div className="unit-card-topline">
                    <span className="unit-number">UNIT {String(unit.unit_no).padStart(2, "0")}</span>
                    <span className="unit-kind">{unit.has_coding ? "Coding" : "Theory"}</span>
                  </div>
                  <h3>{unit.title}</h3>
                  <p className="unit-topic-summary">
                    {unit.topics.slice(0, 3).map((topic) => topic.name).join(" · ")}
                    {unit.topics.length > 3 ? ` · +${unit.topics.length - 3} more` : ""}
                  </p>
                  <p className="unit-readiness">
                    <span className={`readiness-dot ${unit.topics.every((topic) => topic.bank_status === "ready") ? "is-ready" : "is-preparing"}`} />
                    {unit.topics.every((topic) => topic.bank_status === "ready") ? "Questions ready" : "Questions prepare when you open this unit"}
                  </p>
                  <button
                    className="main-btn unit-open-button"
                    type="button"
                    onClick={() => navigate(`/student/unit/${unit.id}`)}
                  >
                    View unit <span aria-hidden="true">→</span>
                  </button>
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
