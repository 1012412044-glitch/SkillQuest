import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import EmptyState from "../components/EmptyState";
import { runsAPI } from "../services/api";

function QuizScreen() {
  const [searchParams] = useSearchParams();
  const runId = searchParams.get("runId");
  const navigate = useNavigate();
  const [question, setQuestion] = useState(null);
  const [answer, setAnswer] = useState("");
  const [feedback, setFeedback] = useState(null);
  const [seconds, setSeconds] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [hintResult, setHintResult] = useState(null);
  const [hintLoading, setHintLoading] = useState(false);
  const timingOut = useRef(false);

  async function loadNext() {
    setError("");
    setFeedback(null);
    setAnswer("");
    setHintResult(null);
    setLoading(true);
    try {
      const response = await runsAPI.next(runId);
      const data = response.data.data;
      if (data.finished) {
        navigate(`/student/results/${runId}`, { replace: true });
        return;
      }
      setQuestion(data);
      setSeconds(data.time_limit_sec);
      timingOut.current = false;
    } catch (requestError) {
      setError(requestError.response?.data?.message || "Unable to load the next question.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    if (runId) loadNext();
    else setLoading(false);
    // A run is selected by its URL query parameter.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runId]);

  useEffect(() => {
    const attemptId = question?.attempt_id;
    if (!runId || !attemptId || feedback) return undefined;

    let timer = null;
    let recordedThisEpisode = false;
    const isUnavailable = () => (
      document.visibilityState === "hidden"
      || (typeof document.hasFocus === "function" && !document.hasFocus())
    );
    const startUnavailableEpisode = () => {
      if (recordedThisEpisode || timer !== null || !isUnavailable()) return;
      timer = window.setTimeout(() => {
        timer = null;
        if (!isUnavailable()) return;
        recordedThisEpisode = true;
        runsAPI.recordTabSwitch(attemptId).catch(() => {
          // Event tracking is best-effort and must not interrupt gameplay.
        });
      }, 3000);
    };
    const endUnavailableEpisode = () => {
      if (isUnavailable()) return;
      if (timer !== null) window.clearTimeout(timer);
      timer = null;
      recordedThisEpisode = false;
    };
    const onVisibilityChange = () => {
      if (isUnavailable()) startUnavailableEpisode();
      else endUnavailableEpisode();
    };

    document.addEventListener("visibilitychange", onVisibilityChange);
    window.addEventListener("blur", startUnavailableEpisode);
    window.addEventListener("focus", endUnavailableEpisode);
    startUnavailableEpisode();
    return () => {
      if (timer !== null) window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      window.removeEventListener("blur", startUnavailableEpisode);
      window.removeEventListener("focus", endUnavailableEpisode);
    };
  }, [runId, question?.attempt_id, feedback]);

  useEffect(() => {
    if (!question || feedback || busy || seconds <= 0) return undefined;
    const timer = window.setInterval(() => setSeconds((value) => Math.max(0, value - 1)), 1000);
    return () => window.clearInterval(timer);
  }, [question, feedback, busy, seconds]);

  useEffect(() => {
    if (seconds !== 0 || !question || feedback || timingOut.current) return;
    timingOut.current = true;
    setBusy(true);
    runsAPI.timeout(question.attempt_id)
      .then((response) => {
        const result = response.data.data;
        setFeedback(result);
        if (result.run_finished) navigate(`/student/results/${runId}`, { replace: true });
      })
      .catch((requestError) => setError(requestError.response?.data?.message || "Unable to record the timeout."))
      .finally(() => setBusy(false));
  }, [seconds, question, feedback, navigate, runId]);

  async function submit() {
    if (!answer || busy || !question) return;
    setBusy(true);
    setError("");
    try {
      const response = await runsAPI.submit(question.attempt_id, answer);
      const result = response.data.data;
      setFeedback(result);
      if (result.run_finished) navigate(`/student/results/${runId}`, { replace: true });
    } catch (requestError) {
      setError(requestError.response?.data?.message || "Unable to submit this answer.");
    } finally {
      setBusy(false);
    }
  }

  async function showHint() {
    if (!question || hintLoading || hintResult || feedback) return;
    setHintLoading(true);
    setError("");
    try {
      const response = await runsAPI.hint(question.attempt_id);
      setHintResult({ ...response.data.data, message: response.data.message });
    } catch (requestError) {
      setError(requestError.response?.data?.message || "Unable to load a hint for this question.");
    } finally {
      setHintLoading(false);
    }
  }

  if (!runId) return <EmptyState eyebrow="NO ACTIVE RUN" title="No run to display" description="Start an unlocked MCQ level with enough saved questions." />;
  if (loading) return <div className="auth-checking" role="status">Loading question...</div>;
  if (!question) return <EmptyState eyebrow="GAMEPLAY" title="Question unavailable" description={error || "This run may have finished or its question bank may be exhausted."} />;

  const item = question.question;
  const pct = Math.round((question.progress.answered / question.progress.total) * 100);
  return (
    <section className="gameplay-shell">
      <div className="gameplay-topline">
        <div><span className="tiny-label">QUESTION {question.seq_no} OF {question.progress.total}</span><h1>{item.topic}</h1></div>
        <div className={`gameplay-timer ${seconds <= Math.ceil(item.time_limit_sec * 0.2) ? "danger" : ""}`} aria-live="polite">{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}</div>
      </div>
      <div className="gameplay-progress"><div style={{ width: `${pct}%` }} /></div>
      {question.difficulty_adjustment && <p className="gameplay-note" role="status">{question.difficulty_adjustment}</p>}
      {error && <p className="auth-error" role="alert">{error}</p>}
      <article className="gameplay-card">
        {item.story && <p className="gameplay-story">{item.story}</p>}
        <h2>{item.question_text}</h2>
        <fieldset className="gameplay-options" disabled={Boolean(feedback) || busy}>
          <legend className="sr-only">Choose an answer</legend>
          {Object.entries(item.options || {}).map(([key, value]) => (
            <label className={answer === key ? "selected" : ""} key={key}>
              <input type="radio" name="answer" value={key} checked={answer === key} onChange={() => setAnswer(key)} />
              <span className="gameplay-option-key">{key}</span><span>{value}</span>
            </label>
          ))}
        </fieldset>
        {!feedback && (
          <div className="gameplay-hint-control">
            <button className="outline-btn" type="button" disabled={busy || hintLoading || Boolean(hintResult)} onClick={showHint}>
              {hintLoading ? "Loading hint..." : hintResult ? "Hint shown" : "Show hint"}
            </button>
            {hintResult && (
              <p className="gameplay-hint" role="status">
                {hintResult.available ? hintResult.hint : hintResult.message}
              </p>
            )}
          </div>
        )}
        {feedback && <div className={`gameplay-feedback ${feedback.is_correct ? "correct" : "incorrect"}`} role="status">
          <strong>{feedback.timed_out ? "Time is up." : feedback.is_correct ? "Correct!" : "Not quite."}</strong>
          <p>{feedback.explanation}</p>
          {!feedback.run_finished && <button className="main-btn" type="button" onClick={loadNext}>Next question</button>}
        </div>}
        {!feedback && <button className="main-btn gameplay-submit" type="button" disabled={!answer || busy} onClick={submit}>{busy ? "Saving..." : "Submit answer"}</button>}
      </article>
      <p className="gameplay-note">Your answer is checked after submission. Correct answers stay hidden until then.</p>
    </section>
  );
}

export default QuizScreen;
