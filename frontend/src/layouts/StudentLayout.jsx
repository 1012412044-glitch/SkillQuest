import { Outlet } from "react-router-dom";
import Sidebar from "../components/Sidebar";
import Topbar from "../components/Topbar";

function StudentLayout() {
  return (
    <div className="app-shell">
      <Sidebar />

      <div className="main-area">
        <Topbar />

        <main className="page-container">
          <Outlet />
        </main>

        <footer className="footer">
          SkillQuest · Placement preparation with purpose.
        </footer>
      </div>
    </div>
  );
}

export default StudentLayout;