import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import EmptyState from "../components/EmptyState";
import QuestionVisual from "../components/QuestionVisual";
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
  const [hintRemaining, setHintRemaining] = useState(5);
  const [xpBalance, setXpBalance] = useState(0);
  const [hintCost, setHintCost] = useState(10);
  const [tabSwitchCount, setTabSwitchCount] = useState(0);
  const [tabNotice, setTabNotice] = useState(null);
  const [pendingOffer, setPendingOffer] = useState(null);
  const [modeBusy, setModeBusy] = useState(false);
  const [easierOffer, setEasierOffer] = useState(null);
  const [easierBusy, setEasierBusy] = useState(false);
  const timingOut = useRef(false);
  const settling = useRef(false);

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
      if (data.pending_topic_offer) {
        setQuestion(null);
        setPendingOffer(null);
        setEasierOffer(data.pending_topic_offer);
        setLoading(false);
        return;
      }
      if (data.pending_offer) {
        setQuestion(null);
        setPendingOffer(data.pending_offer);
        setLoading(false);
        return;
      }
      setPendingOffer(null);
      setEasierOffer(null);
      setQuestion(data);
      setSeconds(data.time_limit_sec);
      setHintRemaining(data.hints_remaining ?? 5);
      setXpBalance(data.xp_balance ?? 0);
      setTabSwitchCount(data.set_progress?.tab_switches ?? 0);
      setHintCost(data.hint_cost_xp ?? 10);
      timingOut.current = false;
      settling.current = false;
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
    if (!runId || !attemptId) return undefined;

    let unavailableSince = null;
    let nextEventIndex = (question?.tab_switch_count || 0) + 1;
    const isUnavailable = () => (
      document.visibilityState === "hidden"
      || (typeof document.hasFocus === "function" && !document.hasFocus())
    );
    const postEvent = async (hiddenSeconds, eventIndex) => {
      const payload = { event_index: eventIndex, hidden_seconds: hiddenSeconds };
      try {
        const response = await runsAPI.recordTabSwitch(attemptId, payload);
        const total = response.data?.data?.run_tab_switch_count;
        if (Number.isFinite(total)) setTabSwitchCount(total);
        setTabNotice({ seconds: hiddenSeconds, index: total || eventIndex });
      } catch (_firstError) {
        try {
          const response = await runsAPI.recordTabSwitch(attemptId, payload);
          const total = response.data?.data?.run_tab_switch_count;
          if (Number.isFinite(total)) setTabSwitchCount(total);
          setTabNotice({ seconds: hiddenSeconds, index: total || eventIndex });
        } catch (_retryError) {
          // Telemetry failure must not interrupt gameplay.
        }
      }
    };
    const startUnavailableEpisode = () => {
      if (unavailableSince === null && isUnavailable()) unavailableSince = Date.now();
    };
    const endUnavailableEpisode = () => {
      if (isUnavailable() || unavailableSince === null) return;
      const awayMs = Date.now() - unavailableSince;
      unavailableSince = null;
      if (awayMs < 3000) return;
      const eventIndex = nextEventIndex++;
      void postEvent(Math.max(3, Math.ceil(awayMs / 1000)), eventIndex);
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
      document.removeEventListener("visibilitychange", onVisibilityChange);
      window.removeEventListener("blur", startUnavailableEpisode);
      window.removeEventListener("focus", endUnavailableEpisode);
    };
  }, [runId, question?.attempt_id, question?.tab_switch_count]);

  useEffect(() => {
    if (!question || feedback || busy || seconds <= 0) return undefined;
    const timer = window.setInterval(() => setSeconds((value) => Math.max(0, value - 1)), 1000);
    return () => window.clearInterval(timer);
  }, [question, feedback, busy, seconds]);

  useEffect(() => {
    if (seconds !== 0 || !question || feedback || timingOut.current) return;
    if (settling.current) return;
    timingOut.current = true;
    settling.current = true;
    setBusy(true);
    runsAPI.timeout(question.attempt_id)
      .then((response) => {
        const result = response.data.data;
        setXpBalance(result.xp_balance ?? xpBalance);
        if (result.suggest_easier) setEasierOffer(result.suggest_easier);
        setFeedback(result);
      })
      .catch((requestError) => {
        setError(requestError.response?.data?.message || "Unable to record the timeout.");
        timingOut.current = false;
        setSeconds(1);
      })
      .finally(() => {
        settling.current = false;
        setBusy(false);
      });
  }, [seconds, question, feedback, busy, navigate, runId]);

  async function submit() {
    if (!answer || busy || !question || settling.current) return;
    settling.current = true;
    setBusy(true);
    setError("");
    try {
      const response = await runsAPI.submit(question.attempt_id, answer);
      const result = response.data.data;
      setXpBalance(result.xp_balance ?? xpBalance);
      if (result.suggest_easier) setEasierOffer(result.suggest_easier);
      setFeedback(result);
    } catch (requestError) {
      setError(requestError.response?.data?.message || "Unable to submit this answer.");
    } finally {
      settling.current = false;
      setBusy(false);
    }
  }

  async function showHint() {
    if (!question || hintLoading || hintResult || feedback) return;
    setHintLoading(true);
    setError("");
    try {
      const response = await runsAPI.hint(question.attempt_id);
      const hintData = response.data.data || {};
      setHintRemaining(hintData.hints_remaining ?? hintRemaining);
      setXpBalance(hintData.xp_balance ?? xpBalance);
      setHintResult({ ...hintData, message: response.data.message });
    } catch (requestError) {
      const hintData = requestError.response?.data?.data || {};
      setHintRemaining(hintData.hints_remaining ?? hintRemaining);
      setXpBalance(hintData.xp_balance ?? xpBalance);
      setError(requestError.response?.data?.message || "Unable to load a hint for this question.");
    } finally {
      setHintLoading(false);
    }
  }

  async function chooseDifficulty(choice) {
    if (modeBusy) return;
    setModeBusy(true);
    setError("");
    try {
      await runsAPI.chooseDifficultyMode(runId, choice);
      setPendingOffer(null);
      await loadNext();
    } catch (requestError) {
      setError(requestError.response?.data?.message || "Unable to save your difficulty choice.");
    } finally {
      setModeBusy(false);
    }
  }

  async function chooseTopicDifficulty(choice) {
    if (!easierOffer || easierBusy) return;
    const recoveringOffer = !feedback;
    setEasierBusy(true);
    try {
      await runsAPI.chooseTopicDifficulty(runId, easierOffer.topic_id, choice);
      setEasierOffer(null);
      if (recoveringOffer) await loadNext();
    } catch (requestError) {
      setError(requestError.response?.data?.message || "Unable to save this subtopic preference.");
    } finally {
      setEasierBusy(false);
    }
  }

  const easierDialog = easierOffer && <section className="gameplay-adaptive-offer" role="dialog" aria-modal="true" aria-labelledby="topic-easier-title">
    <span className="eyebrow">TOPIC SUPPORT</span>
    <h2 id="topic-easier-title">Would easier questions help with {easierOffer.topic_name}?</h2>
    <p>Your results for this topic show more incorrect than correct answers across at least three graded responses. Yes saves Easy questions for the remaining questions in this topic for this set. No keeps the current difficulty.</p>
    {error && <p className="auth-error" role="alert">{error}</p>}
    <div className="gameplay-offer-actions">
      <button className="main-btn" type="button" disabled={easierBusy} onClick={() => chooseTopicDifficulty("accept")}>{easierBusy ? "Saving..." : "Yes, use Easy questions"}</button>
      <button className="outline-btn" type="button" disabled={easierBusy} onClick={() => chooseTopicDifficulty("decline")}>No, keep current difficulty</button>
    </div>
  </section>;

  if (!runId) return <EmptyState eyebrow="NO ACTIVE RUN" title="No run to display" description="Start an unlocked MCQ level with enough saved questions." />;
  if (loading) return <div className="auth-checking" role="status">Loading question...</div>;
  if (pendingOffer) return (
    <section className="gameplay-shell" role="dialog" aria-modal="true" aria-labelledby="difficulty-offer-title">
      <div className="gameplay-adaptive-offer">
        <h1 id="difficulty-offer-title">Choose your question difficulty</h1>
        <p>{pendingOffer.message}</p>
        {error && <p className="auth-error" role="alert">{error}</p>}
        <button className="main-btn" type="button" disabled={modeBusy} onClick={() => chooseDifficulty("accept")}>{pendingOffer.accept}</button>
        <button className="outline-btn" type="button" disabled={modeBusy} onClick={() => chooseDifficulty("decline")}>{pendingOffer.decline}</button>
      </div>
    </section>
  );
  if (!question && easierOffer) return (
    <section className="gameplay-shell">
      {error && <p className="auth-error" role="alert">{error}</p>}
      {easierDialog}
    </section>
  );
  if (!question) return <EmptyState eyebrow="GAMEPLAY" title="Question unavailable" description={error || "This run may have finished or its question bank may be exhausted."} />;

  const item = question.question;
  const pct = Math.round((question.progress.answered / question.progress.total) * 100);
  return (
    <section className="gameplay-shell">
      <div className="gameplay-topline">
        <div><span className="tiny-label">{question.set_label || "QUIZ"} · QUESTION {question.seq_no} OF {question.progress.total}</span><h1>{question.topic?.name || item.topic}</h1><small><span className="gameplay-difficulty-badge">{question.difficulty}</span> · {Math.ceil(question.time_limit_total_sec / 60)} minute limit</small></div>
        <div className={`gameplay-timer ${seconds <= Math.ceil(question.time_limit_total_sec * 0.2) ? "danger" : ""}`} aria-live="polite">{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}</div>
        <div className="gameplay-status-chips"><span>{xpBalance} XP</span><span>Tab switches: {tabSwitchCount}</span>{question.easy_moderate_mode && <span>Easy and Moderate only</span>}</div>
      </div>
      <div className="gameplay-progress"><div style={{ width: `${pct}%` }} /></div>
      {question.difficulty_adjustment && <p className="gameplay-note" role="status">{question.difficulty_adjustment}</p>}
      {question.redistribution_note && <p className="gameplay-note" role="status">{question.redistribution_note}</p>}
      {tabNotice && <p className="gameplay-tab-notice" role="status">You left this tab for {tabNotice.seconds} seconds. Tab switch #{tabNotice.index} was recorded.<button type="button" aria-label="Dismiss tab switch notice" onClick={() => setTabNotice(null)}>Dismiss</button></p>}
      {import.meta.env.VITE_SHOW_LOGIC_PANEL !== "false" && <details className="gameplay-logic-panel">
        <summary>Logic check</summary>
        <p>Set {question.set_progress?.set_number} · {question.set_progress?.difficulty_mode || "legacy"} mode · {question.set_progress?.wrong_in_set ?? 0} wrong answers · {question.set_progress?.tab_switches ?? tabSwitchCount} tab switches</p>
        <table><thead><tr><th>Subtopic</th><th>Quota</th><th>Served so far</th></tr></thead><tbody>{(question.coverage || []).map((row) => <tr key={row.topic_bank_id}><td>{row.name}</td><td>{row.quota}</td><td>{row.served}</td></tr>)}</tbody></table>
      </details>}
      {error && <p className="auth-error" role="alert">{error}</p>}
      {easierDialog}
      <article className="gameplay-card">
        {item.story && <p className="gameplay-story">{item.story}</p>}
        <h2>{item.question_text}</h2>
        <QuestionVisual type={item.visual_type} data={item.visual_data} />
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
            <div className="gameplay-hint-balance" aria-live="polite">
              <span>{hintRemaining} hints left in this set</span><span>{xpBalance} XP available</span>
            </div>
            <button className="outline-btn" type="button" disabled={busy || hintLoading || Boolean(hintResult) || hintRemaining <= 0 || xpBalance < hintCost} onClick={showHint}>
              {hintLoading ? "Loading hint..." : hintResult ? "Hint shown" : xpBalance < hintCost ? `Need ${hintCost} XP` : `Use hint · ${hintCost} XP`}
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
          <p>Correct answer: {feedback.correct_answer} — {item.options?.[feedback.correct_answer]}</p>
          {feedback.explanation && <p>{feedback.explanation}</p>}
          {feedback.run_finished
            ? <button className="main-btn" type="button" disabled={Boolean(easierOffer) || easierBusy} onClick={() => navigate(`/student/results/${runId}`)}>View results</button>
            : <button className="main-btn" type="button" disabled={Boolean(easierOffer) || easierBusy} onClick={loadNext}>Next question</button>}
        </div>}
        {!feedback && <button className="main-btn gameplay-submit" type="button" disabled={!answer || busy} onClick={submit}>{busy ? "Saving..." : "Submit answer"}</button>}
      </article>
      <p className="gameplay-note">Your answer is checked after submission. Correct answers stay hidden until then. Refreshing or reconnecting keeps the server timer running and resumes with its remaining time.</p>
    </section>
  );
}

export default QuizScreen;
