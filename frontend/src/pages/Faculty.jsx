import EmptyState from "../components/EmptyState";

function Faculty() {
  return (
    <div className="faculty-page">
      <div className="page-heading">
        <div>
          <span className="eyebrow">FACULTY VIEW</span>

          <h1>Class-wide learning patterns.</h1>

          <p>
            Understand where students struggle without exposing
            individual answers.
          </p>
        </div>
      </div>

      <EmptyState
        eyebrow="NO CLASS DATA"
        title="No students to report on"
        description="Class analytics will appear when student accounts have real learning activity."
      />
    </div>
  );
}

export default Faculty;