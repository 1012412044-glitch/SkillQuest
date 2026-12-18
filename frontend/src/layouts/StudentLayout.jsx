import { Outlet } from "react-router-dom";
import Sidebar from "../components/Sidebar";
import Topbar from "../components/Topbar";

function StudentLayout() {
  return (
    <div className="student-workspace">
      <Sidebar />
      <div className="sq-student-content">
        <header className="sq-topbar">
          <Topbar />
        </header>
        <main className="sq-student-main">
          <Outlet />
        </main>
        <footer className="sq-student-footer">
          <span>SKILLQUEST</span>
          <span>Learn with intention. Improve with practice.</span>
        </footer>
      </div>
    </div>
  );
}

export default StudentLayout;
