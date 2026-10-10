import { useNavigate } from "react-router-dom";

function SubjectCard({ subject }) {
  const navigate = useNavigate();

  return (
    <button
      className="subject-card"
      onClick={() => navigate("/quests")}
    >
      <div className="subject-top">
        <div className="subject-icon">{subject.icon}</div>
        <span>{subject.progress}%</span>
      </div>

      <h3>{subject.name}</h3>

      <p>{subject.description}</p>

      <div className="subject-progress">
        <div style={{ width: `${subject.progress}%` }} />
      </div>

      <div className="subject-bottom">
        <span>{subject.chapters} chapters</span>
        <span>View path →</span>
      </div>
    </button>
  );
}

export default SubjectCard;