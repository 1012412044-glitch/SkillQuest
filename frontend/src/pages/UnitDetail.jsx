import { useCallback, useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import EmptyState from "../components/EmptyState";
import { subjectsAPI, topicBanksAPI } from "../services/api";

function topicMessage(topic, locked) {
  if (locked) return "Available after unit unlock";
  if (topic.bank_status === "ready") return "Ready";
  if (topic.bank_status === "queued") return "Queued for preparation";
  if (topic.bank_status === "pending") return "Pending preparation";
  if (topic.bank_status === "generating") return "Preparing questions";
  if (topic.bank_status === "paused") return "Paused · reopen this unit later to resume";
  if (topic.bank_status === "failed") return "Preparation needs attention";
  return "Preparation status unavailable";
}

function UnitDetail() {
  const { unitId } = useParams();
  const navigate = useNavigate();
  const [unit, setUnit] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [preparationNote, setPreparationNote] = useState("");
  const [waitingForSetup, setWaitingForSetup] = useState(false);
  const [retryingPreparation, setRetryingPreparation] = useState(false);

  const refreshUnit = useCallback(async () => {
    const response = await subjectsAPI.getUnit(unitId);
    setUnit(response.data.data);
  }, [unitId]);

  useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      setError("");
      setUnit(null);
      setPreparationNote("");
      setWaitingForSetup(false);
      try {
        const response = await subjectsAPI.getUnit(unitId);
        if (!active) return;
        setUnit(response.data.data);
        if (response.data.data.levels?.[0]?.status === "locked") {
          setPreparationNote("This unit is locked. Complete both sets in the previous unit and score at least 36/50 to unlock it.");
          return;
        }
        try {
          const prepResponse = await topicBanksAPI.prepareUnit(unitId);
          if (active) {
            const topics = prepResponse.data.data.topics || [];
            if (topics.some((topic) => topic.status === "waiting_for_setup")) {
              setWaitingForSetup(true);
              setPreparationNote("Question preparation is waiting for Gemini setup. You can return here when preparation is available.");
            } else if (topics.some((topic) => ["generating", "queued"].includes(topic.status))) {
              setPreparationNote("Preparing your questions for this unit. This page will update as they become ready.");
            } else if (topics.some((topic) => topic.status === "paused")) {
              setPreparationNote("A provider request paused part of preparation. Your saved jobs are available to retry.");
            } else if (topics.some((topic) => topic.status === "failed")) {
              setPreparationNote("Some question jobs need attention. Their saved progress is available to retry.");
            }
          }
        } catch (prepError) {
          if (active) setPreparationNote(prepError.response?.data?.message || "Question preparation could not be started.");
        }
        const updated = await subjectsAPI.getUnit(unitId);
        if (active) setUnit(updated.data.data);
      } catch (requestError) {
        if (active) setError(requestError.response?.data?.message || "Unable to load this unit.");
      } finally {
        if (active) setLoading(false);
      }
    }
    load();
    return () => { active = false; };
  }, [unitId]);

  async function retryPreparation() {
    if (retryingPreparation) return;
    setRetryingPreparation(true);
    setError("");
    setPreparationNote("Resuming saved question jobs. Ready topic banks will be reused.");
    try {
      const response = await topicBanksAPI.prepareUnit(unitId, { retry_paused: true });
      const topics = response.data.data.topics || [];
      if (topics.some((topic) => topic.status === "generating" || topic.status === "queued")) {
        setPreparationNote("Resuming saved question jobs. This page will update as topics are validated and saved.");
      } else if (topics.some((topic) => topic.status === "waiting_for_setup")) {
        setWaitingForSetup(true);
        setPreparationNote("Question preparation is waiting for Gemini setup.");
      }
      await refreshUnit();
    } catch (requestError) {
      setError(requestError.response?.data?.message || "Question preparation could not be resumed.");
    } finally {
      setRetryingPreparation(false);
    }
  }

  const hasPendingBank = unit?.topics?.some((topic) => topic.bank_status === "pending");
  const isPreparing = unit?.topics?.some((topic) => ["queued", "generating"].includes(topic.bank_status));
  const shouldPollPreparation = unit?.levels?.[0]?.status !== "locked"
    && !waitingForSetup
    && (hasPendingBank || isPreparing);
  useEffect(() => {
    if (!shouldPollPreparation) return undefined;
    const timer = window.setInterval(() => {
      refreshUnit().catch(() => setPreparationNote("Could not refresh question preparation status."));
    }, 4000);
    return () => window.clearInterval(timer);
  }, [shouldPollPreparation, refreshUnit]);

  if (loading) return <div className="auth-checking" role="status">Opening your unit…</div>;
  if (!unit) return <EmptyState title="Unit unavailable" description={error || "This unit could not be found."} actionLabel="Back to My Syllabus" onAction={() => navigate("/student/syllabus")} />;

  const allReady = unit.topics.length > 0 && unit.topics.every((topic) => topic.bank_status === "ready");
  const hasPausedBank = unit.topics.some((topic) => topic.bank_status === "paused");
  const hasFailedBank = unit.topics.some((topic) => topic.bank_status === "failed");
  const quizLevels = [...unit.levels].sort((left, right) => left.level_no - right.level_no);
  const unitLocked = quizLevels[0]?.status === "locked";

  return (
    <main className="unit-detail-page">
      <button type="button" className="unit-back-link" onClick={() => navigate(`/student/subject/${unit.subject_id}`)}>← Back to learning map</button>
      <header className="unit-detail-hero">
        <span className="eyebrow">UNIT {String(unit.unit_no).padStart(2, "0")} · {unit.has_coding ? "CODING" : "THEORY"} QUEST</span>
        <h1>{unit.title}</h1>
        <p>Complete Set 1 and Set 2. Each has 25 questions; the combined assessment passes at 36 or more correct answers out of 50.</p>
        <span className={`unit-completion-pill${unit.unit_complete ? " is-complete" : ""}`}>
          {unitLocked ? "Unit locked" : unit.unit_complete ? "Unit complete" : allReady ? "Ready to play" : waitingForSetup ? "Preparation waiting for setup" : hasPausedBank ? "Preparation paused" : hasFailedBank ? "Preparation needs attention" : isPreparing ? "Preparing your questions" : "Questions pending"}
        </span>
      </header>

      {error && <p className="auth-error" role="alert">{error}</p>}
      {preparationNote && <p className="unit-preparation-note" role="status">{preparationNote}</p>}
      {(hasPausedBank || hasFailedBank) && !waitingForSetup && (
        <div className="unit-preparation-actions">
          <p>Retrying resumes incomplete jobs and reuses topics that are already ready.</p>
          <button className="main-btn" type="button" disabled={retryingPreparation} onClick={retryPreparation}>
            {retryingPreparation ? "Resuming jobs..." : "Retry paused preparation"}
          </button>
        </div>
      )}

      <section className="unit-detail-section" aria-labelledby="unit-topics-heading">
        <div className="unit-section-heading">
          <div><span className="eyebrow">WHAT YOU’LL LEARN</span><h2 id="unit-topics-heading">Topics in this unit</h2></div>
          <span>{unit.topics.length} topics</span>
        </div>
        <ul className="unit-detail-topics">
          {unit.topics.map((topic) => (
            <li key={topic.id}>
              <span className="topic-check" aria-hidden="true">{topic.bank_status === "ready" ? "✓" : "·"}</span>
              <span className="unit-topic-title">{topic.name}{topic.needs_revision && <small className="revision-tag">Needs revision</small>}</span>
              <span className={`topic-prep-state state-${topic.bank_status}`}>{topicMessage(topic, unitLocked)}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="unit-detail-section quiz-choice-section" aria-labelledby="quiz-choice-heading">
        <div className="unit-section-heading">
          <div><span className="eyebrow">YOUR CHALLENGE</span><h2 id="quiz-choice-heading">Choose a quiz</h2></div>
          <span>Both sets required</span>
        </div>
        <div className="unit-quiz-choices">
          {quizLevels.map((level) => {
            const requiredQuestions = level.required_question_count || (level.level_no === 1 ? 50 : 25);
            const enoughQuestions = level.available_questions >= requiredQuestions || level.status === "in_progress";
            const locked = level.status === "locked";
            const completed = level.status === "completed" || level.status === "passed";
            const disabled = !enoughQuestions || locked || completed;
            const label = level.set_label || `Set ${level.level_no}`;
            const description = level.status === "passed"
              ? "Combined assessment passed"
              : level.status === "completed"
                ? "Set complete · continue to Set 2"
                : level.status === "in_progress"
                  ? "An active set is saved · resume any time"
                  : locked && level.level_no === 2
                    ? "Complete Set 1 to unlock this set"
                    : locked
                      ? "Available after the previous unit passes"
                      : enoughQuestions
                        ? `${level.available_questions} unseen questions · ${requiredQuestions} required`
                        : `Need ${requiredQuestions} unseen questions; ${level.available_questions} are available.`;
            return (
              <article className={`unit-quiz-card${level.status === "passed" ? " quiz-passed" : ""}`} key={level.id}>
                <span className="quiz-letter">{level.level_no}</span>
                <div className="quiz-card-copy">
                  <h3>{label}</h3>
                  <p>{level.level_no === 1 ? "Standard MCQ test" : "Visual and applied MCQ test"} · 25 questions</p>
                  <small>{!enoughQuestions && !locked && !completed ? waitingForSetup ? "Question preparation is waiting for setup." : hasPausedBank ? "Preparation paused. Reopen this unit later to resume." : hasFailedBank ? "Question preparation needs attention." : isPreparing ? "Questions are being prepared." : hasPendingBank ? "Question preparation is pending." : description : description}</small>
                </div>
                <button
                  type="button"
                  className="outline-btn quiz-choice-button"
                  disabled={disabled}
                  onClick={() => navigate(`/student/level/${level.id}`)}
                  aria-label={`Open ${label}`}
                >
                  {level.status === "passed" ? "Passed" : completed ? "Complete" : level.status === "in_progress" ? "Resume →" : locked ? "Locked" : !enoughQuestions && hasPausedBank ? "Paused" : !enoughQuestions && (waitingForSetup || hasPendingBank || isPreparing) ? "Pending" : !enoughQuestions ? "Not ready" : `Start ${label} →`}
                </button>
              </article>
            );
          })}
        </div>
      </section>
    </main>
  );
}

export default UnitDetail;
