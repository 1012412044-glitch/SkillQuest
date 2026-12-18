import { useEffect, useState } from "react";
import { NavLink, useNavigate } from "react-router-dom";
import { authAPI } from "../services/api";

function Topbar() {
  const navigate = useNavigate();
  const [user, setUser] = useState(null);

  useEffect(() => {
    let active = true;
    authAPI.me()
      .then((response) => {
        if (active) setUser(response.data.data);
      })
      .catch(() => {
        if (active) setUser(null);
      });
    return () => { active = false; };
  }, []);

  function signOut() {
    localStorage.removeItem("skillquest_token");
    localStorage.removeItem("skillquest_role");
    navigate("/login", { replace: true });
  }

  const displayName = user?.name || "Student";
  const initials = displayName
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part[0])
    .join("")
    .toUpperCase();

  return (
    <div className="sq-topbar-inner">
      <div className="sq-topbar-context">
        <span className="sq-topbar-kicker">STUDENT WORKSPACE</span>
        <strong>Your learning journey</strong>
      </div>
      <nav className="sq-top-nav" aria-label="Quick navigation">
        <NavLink to="/student" end>Overview</NavLink>
        <NavLink to="/student/subjects">Explore</NavLink>
        <NavLink to="/student/analytics">Progress</NavLink>
      </nav>
      <div className="sq-topbar-actions">
        <div className="sq-account">
          <span className="sq-account-avatar" aria-hidden="true">{initials || "S"}</span>
          <span className="sq-account-copy">
            <strong>{displayName}</strong>
            <small>{user?.role === "teacher" ? "Teacher" : "Student"}</small>
          </span>
        </div>
        <button className="sq-signout" type="button" onClick={signOut}>Sign out</button>
      </div>
    </div>
  );
}

export default Topbar;
