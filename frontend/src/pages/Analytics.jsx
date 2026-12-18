import { useEffect, useMemo, useState } from "react";
import EmptyState from "../components/EmptyState";
import ActivityIcon from "../components/ActivityIcon";
import { analyticsAPI, authAPI, subjectsAPI } from "../services/api";

const percent = (value) => value == null ? "—" : `${Number(value).toFixed(1)}%`;

function assessmentSets(run) {
  return (run.sets || []).map((set) => (
    set.status === "not_started"
      ? `${set.label}: not started`
      : `${set.label}: ${set.correct_count || 0}/${set.question_count || 25}`
  )).join(" · ");
}

function Analytics() {
  const [subjects, setSubjects] = useState([]);
  const [subjectId, setSubjectId] = useState("");
  const [units, setUnits] = useState([]);
  const [data, setData] = useState(null);
  const [unitId, setUnitId] = useState(null);
  const [topicBankId, setTopicBankId] = useState(null);
  const [loadingSubjects, setLoadingSubjects] = useState(true);
  const [loadingAnalytics, setLoadingAnalytics] = useState(false);
  const [error, setError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);
  const [totalXp, setTotalXp] = useState(null);

  useEffect(() => {
    let active = true;
    authAPI.me()
      .then((response) => { if (active) setTotalXp(response.data.data.total_xp); })
      .catch(() => { if (active) setTotalXp(null); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    const refresh = () => setRefreshKey((value) => value + 1);
    window.addEventListener("focus", refresh);
    window.addEventListener("pageshow", refresh);
    return () => {
      window.removeEventListener("focus", refresh);
      window.removeEventListener("pageshow", refresh);
    };
  }, []);

  useEffect(() => {
    let active = true;
    subjectsAPI.getAll()
      .then((response) => { if (active) setSubjects(response.data.data || []); })
      .catch((requestError) => {
        if (active) setError(requestError.response?.data?.message || "Unable to load subjects.");
      })
      .finally(() => { if (active) setLoadingSubjects(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!subjectId) {
      setData(null);
      setUnits([]);
      setLoadingAnalytics(false);
      return undefined;
    }
    let active = true;
    setLoadingAnalytics(true);
    setError("");
    Promise.all([analyticsAPI.student(subjectId), subjectsAPI.getUnits(subjectId)])
      .then(([analyticsResponse, unitsResponse]) => {
        if (!active) return;
        setData(analyticsResponse.data.data);
        setUnits(unitsResponse.data.data || []);
      })
      .catch((requestError) => {
        if (active) setError(requestError.response?.data?.message || "Unable to load this subject's analytics.");
      })
      .finally(() => { if (active) setLoadingAnalytics(false); });
    return () => { active = false; };
  }, [subjectId, refreshKey]);

  const selectedSubject = subjects.find((subject) => String(subject.id) === subjectId);
  const selectedUnit = units.find((unit) => unit.id === unitId);
  const selectedTopic = selectedUnit?.topics?.find((topic) => topic.topic_bank_id === topicBankId);
  const subjectRuns = data?.quiz_runs || [];
  const subjectSubtopics = data?.subtopics || [];
  const selectedUnitRuns = selectedUnit
    ? subjectRuns.filter((run) => run.unit_id === selectedUnit.id)
    : [];
  const selectedUnitSubtopics = selectedUnit
    ? subjectSubtopics.filter((row) => row.unit_id === selectedUnit.id)
    : [];
  const selectedTopicPerformance = selectedUnitSubtopics.find(
    (row) => row.topic_bank_id === topicBankId,
  );

  const unitSummaries = useMemo(() => units.map((unit) => {
    const runs = subjectRuns.filter((run) => run.unit_id === unit.id);
    const topicRows = subjectSubtopics.filter((row) => row.unit_id === unit.id);
    const attempts = topicRows.reduce((total, row) => total + row.question_attempts, 0);
    const correct = topicRows.reduce((total, row) => total + row.correct_answers, 0);
    const terminalRuns = runs.filter((run) => ["passed", "failed"].includes(run.status));
    const status = unit.unit_complete
      ? "Passed"
      : unit.levels?.some((level) => level.status === "unlocked")
        ? "Ready"
        : unit.levels?.length ? "Locked" : "Pending";
    return {
      ...unit,
      runs,
      attempts,
      correct,
      accuracy: attempts ? (correct * 100) / attempts : null,
      passed: terminalRuns.filter((run) => run.status === "passed").length,
      failed: terminalRuns.filter((run) => run.status === "failed").length,
      revisionCount: unit.topics?.filter((topic) => topic.needs_revision).length || 0,
      status,
    };
  }), [units, subjectRuns, subjectSubtopics]);

  function chooseSubject(value) {
    setSubjectId(value);
    setUnitId(null);
    setTopicBankId(null);
    setData(null);
  }

  const difficultySummary = (row) => ["easy", "moderate", "hard"].map((key) => {
    const item = row.difficulty_breakdown[key];
    const label = key[0].toUpperCase() + key.slice(1);
    return `${label}: ${item.correct_answers}/${item.question_attempts} correct`;
  }).join(" · ");

  return (
    <div className="student-analytics-page">
      <header className="student-analytics-hero">
        <div>
          <span className="student-kicker">PERFORMANCE OVERVIEW</span>
          <h1>{selectedSubject ? `${selectedSubject.name} performance` : "Understand your progress"}</h1>
          <p>Review saved results by subject, unit, and subtopic.</p>
        </div>
        <div className="analytics-subject-control">
          <label htmlFor="student-analytics-subject">SUBJECT</label>
          <select
            id="student-analytics-subject"
            value={subjectId}
            onChange={(event) => chooseSubject(event.target.value)}
            disabled={loadingSubjects}
          >
            <option value="">Select a subject</option>
            {subjects.map((subject) => <option key={subject.id} value={subject.id}>{subject.name}</option>)}
          </select>
        </div>
      </header>

      {error && <p className="auth-error" role="alert">{error}</p>}
      {loadingSubjects ? (
        <div className="auth-checking" role="status">Loading subjects...</div>
      ) : !subjectId ? (
        <EmptyState title="Choose a subject" description="Subject analytics stay separate. Select one of your four subjects to continue." />
      ) : loadingAnalytics ? (
        <div className="auth-checking" role="status">Loading {selectedSubject?.name || "subject"} analytics...</div>
      ) : data && (
        <>
          <div className="analytics-subject-context">
            <strong>{selectedSubject.name}</strong>
            <span>{selectedSubject.latest_syllabus?.status === "processed" ? "Syllabus processed" : selectedSubject.latest_syllabus ? `Syllabus ${selectedSubject.latest_syllabus.status}` : "No syllabus yet"}</span>
          </div>

          {selectedSubject?.latest_syllabus?.status !== "processed" || selectedSubject?.latest_syllabus?.analysis_status !== "completed" ? (
            <p className="analytics-empty-note" role="status">No processed syllabus for this subject yet. Your activity totals are shown below; upload and analyze a syllabus to open the unit learning map.</p>
          ) : null}

          {!selectedUnit ? (
            <>
              <div className="analytics-stat-grid student-summary-grid">
                <AnalyticsStat icon="chart" label="QUESTION ACCURACY" value={percent(data.summary.accuracy_pct)} note={`${data.summary.correct_answers} correct of ${data.summary.question_attempts} graded questions`} />
                <AnalyticsStat icon="clipboard" label="QUIZ ATTEMPTS" value={data.summary.quiz_attempts} note="Saved quiz attempts" />
                <AnalyticsStat icon="check" label="PASSED QUIZZES" value={data.summary.passed_quiz_attempts} note="Successfully passed" />
                <AnalyticsStat icon="clock" label="NOT YET PASSED" value={data.summary.failed_quiz_attempts} note="Completed without a pass" />
                <AnalyticsStat icon="star" label="TOTAL XP" value={totalXp} note={`XP earned in this subject: ${data.summary.xp_earned || 0}`} />
                <AnalyticsStat icon="flag" label="NEEDS REVISION" value={data.summary.needs_revision_count} note="At least 5 graded answers and below 60% accuracy" />
              </div>

              {data.status === "empty" && <p className="analytics-empty-note" role="status">{data.message}</p>}

              <section className="white-card teacher-table">
                <div className="card-heading">
                  <span>UNITS</span>
                  <p>Open a unit to review its quiz history and subtopic performance.</p>
                </div>
                {unitSummaries.length === 0 ? (
                  <p>No units are available for this processed syllabus yet.</p>
                ) : (
                  <div className="analytics-unit-grid">
                    {unitSummaries.map((unit) => (
                      <button className="analytics-unit-card" type="button" key={unit.id} onClick={() => { setUnitId(unit.id); setTopicBankId(null); }}>
                        <span className={`analytics-status status-${unit.status.toLowerCase().replaceAll(" ", "-")}`}>{unit.status}</span>
                        <strong>Unit {unit.unit_no}: {unit.title}</strong>
                        <span>{unit.runs.length} quiz attempts · {percent(unit.accuracy)} accuracy</span>
                        <small>{unit.passed} passed · {unit.failed} failed · {unit.revisionCount} revision subtopics</small>
                      </button>
                    ))}
                  </div>
                )}
              </section>

              <section className="white-card teacher-table">
                <div className="card-heading">
                  <span>QUIZ HISTORY</span>
                  <p>Only runs associated with {selectedSubject.name} are listed.</p>
                </div>
                {subjectRuns.length === 0 ? <p>No quiz attempts have been saved for this subject yet.</p> : (
                  <div className="teacher-table-scroll">
                    <table>
                      <thead><tr><th>Unit</th><th>Quiz</th><th>Status</th><th>Score</th><th>Answers</th></tr></thead>
                      <tbody>{subjectRuns.map((run) => (
                        <tr key={run.assessment_id ? `assessment-${run.assessment_id}` : `run-${run.run_id}`}>
                          <td>{run.unit_no}. {run.unit}</td><td>{run.quiz_label}</td>
                          <td>{run.status}</td><td>{percent(run.score_pct)}</td>
                          <td>{run.correct_count} correct · {run.answered_count}/{run.question_count}</td>
                        </tr>
                      ))}</tbody>
                    </table>
                  </div>
                )}
              </section>
            </>
          ) : (
            <>
              <div className="analytics-drilldown-nav">
                <button className="outline-btn" type="button" onClick={() => { setUnitId(null); setTopicBankId(null); }}>← Back to units</button>
                <button className="text-button" type="button" onClick={() => chooseSubject("")}>← Back to subjects</button>
              </div>
              <h2>Unit {selectedUnit.unit_no}: {selectedUnit.title}</h2>
              {!selectedTopic ? (
                <>
                  <div className="analytics-stat-grid">
                    <AnalyticsStat label="QUESTION ACCURACY" value={percent(unitSummaries.find((unit) => unit.id === selectedUnit.id)?.accuracy)} note={`${selectedUnitSubtopics.reduce((sum, row) => sum + row.correct_answers, 0)} correct answers in this unit`} />
                    <AnalyticsStat label="QUIZ ATTEMPTS" value={selectedUnitRuns.length} note={`${selectedUnitRuns.filter((run) => run.status === "passed").length} passed · ${selectedUnitRuns.filter((run) => run.status === "failed").length} failed`} />
                    <AnalyticsStat label="SUBTOPICS" value={selectedUnit.topics.length} note="Saved for this unit" />
                    <AnalyticsStat label="NEEDS REVISION" value={selectedUnit.topics.filter((topic) => topic.needs_revision).length} note="At least 5 graded answers and below 60% accuracy" />
                  </div>

                  <section className="white-card teacher-table">
                    <div className="card-heading"><span>SUBTOPICS</span><p>Select a subtopic to see its saved answers and performance.</p></div>
                    {selectedUnit.topics.length === 0 ? <p>No subtopics are saved for this unit.</p> : (
                      <div className="analytics-unit-grid">
                        {selectedUnit.topics.map((topic) => {
                          const row = selectedUnitSubtopics.find((item) => item.topic_bank_id === topic.topic_bank_id);
                          return (
                            <button className="analytics-unit-card" type="button" key={topic.id} onClick={() => setTopicBankId(topic.topic_bank_id)}>
                              <strong>{topic.name}</strong>
                              <span>{row ? `${row.question_attempts} responses · ${percent(row.accuracy_pct)} accuracy` : "No saved responses yet"}</span>
                              <small>{topic.needs_revision ? `Needs Revision · ${topic.incorrect_distinct_questions} distinct wrong questions` : `${topic.incorrect_distinct_questions} distinct wrong questions`}</small>
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </section>

                  <section className="white-card teacher-table">
                    <div className="card-heading"><span>UNIT ASSESSMENT HISTORY</span><p>Each two-set assessment is counted once; set scores remain visible separately.</p></div>
                    {selectedUnitRuns.length === 0 ? <p>No quiz attempts have been saved for this unit.</p> : (
                      <div className="teacher-table-scroll"><table>
                        <thead><tr><th>Assessment</th><th>Set scores</th><th>Combined status</th><th>Combined score</th><th>Correct / answered</th></tr></thead>
                        <tbody>{selectedUnitRuns.map((run) => <tr key={run.assessment_id ? `assessment-${run.assessment_id}` : `legacy-${run.run_id}`}><td>{run.quiz_label}</td><td>{assessmentSets(run) || "Historical single-set run"}</td><td>{run.status}</td><td>{percent(run.score_pct)}</td><td>{run.correct_count}/{run.answered_count} of {run.question_count}</td></tr>)}</tbody>
                      </table></div>
                    )}
                  </section>
                </>
              ) : (
                <>
                  <div className="analytics-drilldown-nav">
                    <button className="outline-btn" type="button" onClick={() => setTopicBankId(null)}>← Back to subtopics</button>
                    <button className="text-button" type="button" onClick={() => { setUnitId(null); setTopicBankId(null); }}>← Back to units</button>
                  </div>
                  <section className="white-card teacher-table">
                    <div className="card-heading"><span>{selectedTopic.name}</span><p>Saved performance for this subtopic in {selectedSubject.name}.</p></div>
                    {selectedTopicPerformance ? (
                      <>
                        <div className="analytics-stat-grid">
                          <AnalyticsStat label="ACCURACY" value={percent(selectedTopicPerformance.accuracy_pct)} note={`${selectedTopicPerformance.correct_answers} correct of ${selectedTopicPerformance.question_attempts} responses`} />
                          <AnalyticsStat label="INCORRECT ANSWERS" value={selectedTopicPerformance.incorrect_answers} note={`${selectedTopicPerformance.incorrect_distinct_questions} distinct questions`} />
                          <AnalyticsStat label="HINTS USED" value={selectedTopicPerformance.hint_usage_count} note="Saved for this subtopic" />
                          <AnalyticsStat label="REVISION STATUS" value={selectedTopicPerformance.needs_revision ? "Needs Revision" : "On track"} note="Needs 5+ graded answers and accuracy below 60%" />
                        </div>
                        <p>{difficultySummary(selectedTopicPerformance)}</p>
                        <p>Average response time: {selectedTopicPerformance.average_response_time_sec == null ? "—" : `${selectedTopicPerformance.average_response_time_sec}s`} · Tab switches: {selectedTopicPerformance.tab_switch_count} (observation only)</p>
                      </>
                    ) : <EmptyState title="No saved responses" description="This subtopic has not appeared in a saved quiz attempt for this subject." />}
                  </section>
                </>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}

function AnalyticsStat({ icon = "chart", label, value, note }) {
  return (
    <article className="analytics-stat">
      <span className="analytics-stat-symbol"><ActivityIcon name={icon} /></span>
      <div className="analytics-stat-copy">
        <span>{label}</span>
        <strong>{value ?? "—"}</strong>
        <small>{note}</small>
      </div>
    </article>
  );
}

export default Analytics;
