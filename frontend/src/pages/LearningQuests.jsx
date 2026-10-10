import { useNavigate } from "react-router-dom";
import EmptyState from "../components/EmptyState";

function LearningQuests() {
  const navigate = useNavigate();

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

      <EmptyState
        title="No learning path yet"
        description="Units will appear after a syllabus is processed and confirmed."
        actionLabel="Open syllabus setup"
        onAction={() => navigate("/student/syllabus")}
      />
    </>
  );
}

export default LearningQuests;