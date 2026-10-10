import { useEffect, useState } from "react";
import EmptyState from "../components/EmptyState";
import { analyticsAPI } from "../services/api";

function Analytics() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    analyticsAPI.student()
      .then((response) => {
        if (active) setData(response.data.data);
      })
      .catch((requestError) => {
        if (active) setError(requestError.response?.data?.message || "Unable to load your learning analytics.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const summary = data?.summary || {};
  const percent = (value) => value == null ? "—" : `${Number(value).toFixed(1)}%`;
  const difficultySummary = (row) => ["easy", "moderate", "hard"].map((key) => {
    const item = row.difficulty_breakdown[key];
    const label = key[0].toUpperCase() + key.slice(1);
    return `${label}: ${item.correct_answers}/${item.question_attempts || 0}`;
  }).join(" · ");

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">MY ANALYTICS</span>
          <h1>Your learning progress.</h1>
          <p>These summaries come from your saved quiz attempts and responses.</p>
        </div>
      </div>

      {error && <p className="auth-error" role="alert">{error}</p>}
      {loading ? (
        <div className="auth-checking" role="status">Loading your analytics...</div>
      ) : data?.status === "empty" ? (
        <EmptyState title="No analytics yet" description={data.message} />
      ) : data && (
        <>
          <div className="analytics-stat-grid">
            <AnalyticsStat label="QUESTION ACCURACY" value={percent(summary.accuracy_pct)} note={`${summary.correct_answers} correct of ${summary.question_attempts} graded questions`} />
            <AnalyticsStat label="QUIZ ATTEMPTS" value={summary.quiz_attempts} note={`${summary.passed_quiz_attempts} passed · ${summary.failed_quiz_attempts} failed`} />
            <AnalyticsStat label="NEEDS REVISION" value={summary.needs_revision_count} note="Subtopics with five distinct wrong questions" />
            <AnalyticsStat label="RESPONSE TIME" value={summary.average_response_time_sec == null ? "—" : `${summary.average_response_time_sec}s`} note={`${summary.hint_usage_count} hints used`} />
          </div>

          <section className="white-card teacher-table">
            <div className="card-heading">
              <span>SUBTOPIC PROGRESS</span>
              <p>Tab-switch counts are observations only and do not affect quiz results.</p>
            </div>
            {data.subtopics.length === 0 ? (
              <p>No graded question attempts are available yet.</p>
            ) : (
              <div className="teacher-table-scroll">
                <table>
                  <thead><tr><th>Subject and unit</th><th>Subtopic</th><th>Correct / wrong / timeout</th><th>Difficulty</th><th>Response time</th><th>Hints</th><th>Tab switches</th><th>Status</th></tr></thead>
                  <tbody>
                    {data.subtopics.map((row) => (
                      <tr key={`${row.subject_id}-${row.unit_id}-${row.topic_bank_id}`}>
                        <td>{row.subject} · Unit {row.unit_no}: {row.unit}</td>
                        <td>{row.subtopic}</td>
                        <td>{row.correct_answers} / {row.incorrect_answers} / {row.timeouts}<small>{percent(row.accuracy_pct)} accuracy</small></td>
                        <td><small>{difficultySummary(row)}</small></td>
                        <td>{row.average_response_time_sec == null ? "—" : `${row.average_response_time_sec}s`}<small>{row.why}</small></td>
                        <td>{row.hint_usage_count}</td>
                        <td>{row.tab_switch_count}<small>Observation only</small></td>
                        <td>{row.needs_revision ? <span className="needs-revision-label">Needs Revision</span> : "On track"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <section className="white-card teacher-table">
            <div className="card-heading">
              <span>QUIZ HISTORY</span>
              <p>Saved scores and pass/fail outcomes for your quizzes.</p>
            </div>
            {data.quiz_runs.length === 0 ? <p>No quiz runs have been saved yet.</p> : (
              <div className="teacher-table-scroll">
                <table>
                  <thead><tr><th>Quiz</th><th>Subject and unit</th><th>Status</th><th>Score</th><th>Questions answered</th></tr></thead>
                  <tbody>
                    {data.quiz_runs.map((run) => (
                      <tr key={run.run_id}>
                        <td>{run.quiz_label}</td>
                        <td>{run.subject} · Unit {run.unit_no}: {run.unit}</td>
                        <td>{run.status}</td>
                        <td>{percent(run.score_pct)}</td>
                        <td>{run.correct_count} correct · {run.answered_count}/{run.question_count} answered</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </>
  );
}

function AnalyticsStat({ label, value, note }) {
  return (
    <div className="analytics-stat">
      <span>{label}</span>
      <strong>{value ?? 0}</strong>
      <small>{note}</small>
    </div>
  );
}

export default Analytics;
