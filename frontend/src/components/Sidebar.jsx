import { NavLink } from "react-router-dom";

const links = [
  { path: "/dashboard", label: "Overview", icon: "▦" },
  { path: "/syllabus", label: "My syllabus", icon: "▤" },
  { path: "/quests", label: "Learning quests", icon: "⌁" },
  { path: "/practice", label: "Practice & assessments", icon: "</>" },
  { path: "/analytics", label: "My analytics", icon: "⌁" },
];

function Sidebar() {
  return (
    <aside className="sidebar">
      <div className="sidebar-logo">
        <div className="logo-box">S</div>
        <span>SkillQuest</span>
      </div>

      <div className="workspace-box">
        <small>STUDENT WORKSPACE</small>
        <strong>SkillQuest workspace</strong>
      </div>

      <nav className="sidebar-nav">
        {links.map((link) => (
          <NavLink
            key={link.path}
            to={link.path}
            className={({ isActive }) =>
              isActive ? "nav-item active" : "nav-item"
            }
          >
            <span className="nav-icon">{link.icon}</span>
            <span>{link.label}</span>
          </NavLink>
        ))}
      </nav>

      <div className="learning-track">
        <small>YOUR LEARNING TRACK</small>
        <strong>Four starting subjects</strong>
        <span>No syllabus added</span>
      </div>

      <div className="sidebar-bottom">
        <span>Help & resources</span>
        <span>Settings</span>
        <small>Learn. Play. Improve. Master.</small>
      </div>
    </aside>
  );
}

export default Sidebar;