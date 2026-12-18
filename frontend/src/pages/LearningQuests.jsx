import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import EmptyState from "../components/EmptyState";
import { subjectsAPI } from "../services/api";

function LearningQuests() {
  const navigate = useNavigate();
  const [subjects, setSubjects] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    subjectsAPI.getAll()
      .then((response) => { if (active) setSubjects(response.data.data); })
      .catch((requestError) => {
        if (active) setError(requestError.response?.data?.message || "Unable to load your learning map.");
      })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  const startedSubjects = subjects.filter((subject) => subject.latest_syllabus?.analysis_status === "completed");

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">LEARNING QUEST</span>

          <h1>Your syllabus, as a journey.</h1>

          <p>
            Complete each chapter to unlock the next challenge.
          </p>
        </div>
      </div>

      {error && <p className="auth-error" role="alert">{error}</p>}
      {loading ? <div className="auth-checking" role="status">Loading your learning map…</div> : startedSubjects.length ? (
        <section className="quest-subject-grid" aria-label="Subjects with analyzed syllabi">
          {startedSubjects.map((subject) => (
            <article className="quest-subject-card" key={subject.id}>
              <span className="eyebrow">{subject.code}</span>
              <h2>{subject.name}</h2>
              <p>Your analyzed units are ready to explore.</p>
              <button className="main-btn" type="button" onClick={() => navigate(`/student/subject/${subject.id}`)}>Open learning map →</button>
            </article>
          ))}
        </section>
      ) : (
        <EmptyState
          title="Your learning map starts with a syllabus"
          description="Upload a syllabus, then choose Analyze with Gemini to turn its real units into a learning path."
          actionLabel="Open My Syllabus"
          onAction={() => navigate("/student/syllabus")}
        />
      )}
    </>
  );
}

export default LearningQuests;
