import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import EmptyState from "../components/EmptyState";
import { subjectsAPI } from "../services/api";

function Dashboard() {
  const navigate = useNavigate();
  const [subjects, setSubjects] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    subjectsAPI.getAll()
      .then((response) => {
        if (active) setSubjects(response.data.data);
      })
      .catch((requestError) => {
        if (active) {
          setError(requestError.response?.data?.message || "Unable to load subjects.");
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, []);

  if (loading) {
    return <div className="auth-checking" role="status">Loading subjects...</div>;
  }

  return (
    <>
      <div className="page-title">
        <div>
          <span className="eyebrow">STUDENT DASHBOARD</span>
          <h1>Your preparation starts here.</h1>
          <p>Choose a subject and add your own syllabus to begin.</p>
        </div>
      </div>

      {error ? (
        <p className="auth-error" role="alert">{error}</p>
      ) : (
        <section className="four-subjects" aria-label="Starting subject catalog">
          {subjects.map((subject) => (
            <button
              className="large-subject"
              key={subject.id}
              type="button"
              onClick={() => navigate(`/student/subject/${subject.id}`)}
            >
              <div className="large-subject-icon">{subject.code.slice(0, 2)}</div>
              <h2>{subject.name}</h2>
              <p>{subject.domain || "Technical interview preparation"}</p>
              <span>{subject.latest_syllabus ? `Syllabus ${subject.latest_syllabus.status}` : "No syllabus yet"}</span>
            </button>
          ))}
          {subjects.length === 0 && (
            <EmptyState title="No subjects are configured" description="Apply the latest database migration to load the starting catalog." />
          )}
        </section>
      )}

      <EmptyState
        title="No learning activity yet"
        description="Progress and analytics stay empty until real activity is recorded."
      />
    </>
  );
}

export default Dashboard;
import { useNavigate } from "react-router-dom";
import EmptyState from "../components/EmptyState";
import { subjects } from "../data/subjects";

function Dashboard() {
  const navigate = useNavigate();

  return (
    <>
      <div className="page-heading">
        <div>
          <span className="eyebrow">STUDENT DASHBOARD</span>

          <h1>Your preparation starts here.</h1>

          <p>
            Your learning activity and progress will appear after you begin a
            real learning path.
          </p>
        </div>
      </div>

      <section className="four-subjects" aria-label="Starting subject catalog">
        {subjects.map((subject) => (
          <button
            className="large-subject"
            key={subject.id}
            onClick={() => navigate(`/student/subject/${subject.id}`)}
          >
            <div className="large-subject-icon">{subject.icon}</div>
            <h2>{subject.name}</h2>
            <p>{subject.description}</p>
            <span>View subject →</span>
          </button>
        ))}
      </section>

      <EmptyState
        title="No learning activity yet"
        description="There are no syllabus, level, or progress records for this account."
        actionLabel="Open syllabus setup"
        onAction={() => navigate("/student/syllabus")}
      />
    </>
  );
}

export default Dashboard;