import { Link, NavLink } from "react-router-dom";

const links = [
  { path: "/student", label: "Overview", icon: "overview" },
  { path: "/student/subjects", label: "Subjects", icon: "syllabus" },
  { path: "/student/syllabus", label: "My syllabus", icon: "syllabus" },
  { path: "/student/quests", label: "Learning quests", icon: "quests" },
  { path: "/student/analytics", label: "My analytics", icon: "analytics" },
];

function NavIcon({ name }) {
  const common = {
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round",
    strokeLinejoin: "round",
  };

  const drawings = {
    overview: <><rect x="3" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="3" width="7" height="5" rx="1.5" /><rect x="14" y="12" width="7" height="9" rx="1.5" /><rect x="3" y="14" width="7" height="7" rx="1.5" /></>,
    syllabus: <><path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v16H6.5A2.5 2.5 0 0 0 4 21z" /><path d="M4 5.5v15A2.5 2.5 0 0 1 6.5 18H20" /><path d="M8 7h8M8 11h8" /></>,
    quests: <><circle cx="12" cy="12" r="9" /><path d="m12 7 1.4 3.6L17 12l-3.6 1.4L12 17l-1.4-3.6L7 12l3.6-1.4z" /></>,
    analytics: <><path d="M4 20V10M10 20V4M16 20v-7M22 20H2" /></>,
  };

  return <svg aria-hidden="true" viewBox="0 0 24 24" {...common}>{drawings[name]}</svg>;
}

function Sidebar() {
  return (
    <aside className="sq-student-sidebar">
      <Link className="sq-brand" to="/student" aria-label="SkillQuest overview">
        <span className="sq-brand-mark">S</span>
        <span>SkillQuest<small>STUDENT SPACE</small></span>
      </Link>

      <div className="sq-sidebar-label">LEARNING</div>
      <nav className="sq-sidebar-nav" aria-label="Student navigation">
        {links.map((link) => (
          <NavLink
            key={link.path}
            to={link.path}
            end={link.path === "/student"}
            className={({ isActive }) => isActive ? "sq-nav-item active" : "sq-nav-item"}
          >
            <span className="sq-nav-icon"><NavIcon name={link.icon} /></span>
            <span>{link.label}</span>
          </NavLink>
        ))}
      </nav>

      <div className="sq-sidebar-note">
        <span className="sq-sidebar-note-icon" aria-hidden="true">+</span>
        <small>YOUR LEARNING TRACK</small>
        <strong>Build a focused path</strong>
        <span>Your progress is saved as you learn.</span>
      </div>

      <div className="sq-sidebar-bottom">
        <span>Learn. Explore. Grow.</span>
      </div>
    </aside>
  );
}

export default Sidebar;
