import {
  useEffect,
  useState
} from "react";

import {
  Navigate,
  NavLink,
  Outlet,
  Route,
  Routes,
  Link,
  useNavigate,
  useParams,
  useSearchParams
} from "react-router-dom";

import { analyticsAPI, authAPI, levelsAPI, runsAPI, subjectsAPI } from "./services/api";
import EmptyState from "./components/EmptyState";
import MySyllabus from "./pages/MySyllabus";
import QuizScreen from "./pages/QuizScreen";
import StudentAnalytics from "./pages/Analytics";
import "./index.css";


/* =========================================================
   APP ROUTES
========================================================= */

function RequireRole({ role, children }) {
  const [status, setStatus] = useState("checking");
  const [currentRole, setCurrentRole] = useState("");

  useEffect(() => {
    let active = true;

    if (!localStorage.getItem("skillquest_token")) {
      setStatus("unauthenticated");
      return () => {
        active = false;
      };
    }

    authAPI.me()
      .then((response) => {
        if (!active) return;
        const user = response.data.data;
        localStorage.setItem("skillquest_role", user.role);
        setCurrentRole(user.role);
        setStatus(user.role === role ? "allowed" : "wrong-role");
      })
      .catch(() => {
        if (!active) return;
        localStorage.removeItem("skillquest_token");
        localStorage.removeItem("skillquest_role");
        setStatus("unauthenticated");
      });

    return () => {
      active = false;
    };
  }, [role]);

  if (status === "checking") {
    return <div className="auth-checking" role="status">Checking session...</div>;
  }

  if (status === "unauthenticated") {
    return <Navigate to="/login" replace />;
  }

  if (status === "wrong-role") {
    return <Navigate to={currentRole === "teacher" ? "/teacher" : "/student"} replace />;
  }

  return children;
}

function App() {

  return (

    <Routes>

      <Route
        path="/"
        element={
          <Navigate
            to="/login"
            replace
          />
        }
      />

      <Route
        path="/login"
        element={<Login />}
      />

      <Route
        path="/register"
        element={<Register />}
      />


      {/* STUDENT */}

      <Route
        path="/student"
        element={
          <RequireRole role="student">
            <StudentLayout />
          </RequireRole>
        }
      >

        <Route
          index
          element={<Dashboard />}
        />

        <Route
          path="syllabus"
          element={<MySyllabus />}
        />

        <Route
          path="subjects"
          element={<Subjects />}
        />

        <Route
          path="subject/:subjectId"
          element={<SubjectUnits />}
        />

        <Route
          path="level/:levelId"
          element={<LevelSetup />}
        />

        <Route
          path="quiz/:levelId"
          element={<QuizScreen />}
        />

        <Route
          path="results/:runId"
          element={<RunResults />}
        />

        <Route
          path="analytics"
          element={<StudentAnalytics />}
        />

      </Route>


      {/* TEACHER */}

      <Route
        path="/teacher"
        element={
          <RequireRole role="teacher">
            <TeacherDashboard />
          </RequireRole>
        }
      />


      <Route
        path="*"
        element={
          <Navigate
            to="/login"
            replace
          />
        }
      />

    </Routes>

  );

}


/* =========================================================
   LOGO
========================================================= */

function Logo() {

  return (

    <Link
      to="/student"
      className="logo"
    >

      <span className="logo-mark">
        S
      </span>

      <span>
        SkillQuest
      </span>

    </Link>

  );

}


/* =========================================================
   AUTH LEFT SIDE
========================================================= */

function AuthBrand() {

  return (

    <div className="auth-left">

      <Logo />

      <div className="auth-brand-content">

        <span className="tiny-label">
          BUILT FOR YOUR NEXT CHAPTER
        </span>

        <h2>
          Your preparation.
          <br />
          A purposeful path.
        </h2>

        <p className="brand-tagline">
          Learn. Play. Improve. Master.
        </p>

        <p className="brand-description">
          Turn your syllabus into focused
          technical quests. Build the
          understanding, practice and
          confidence for your next interview.
        </p>


          <div className="chapter-preview">
            <h3>Start with one of four subjects.</h3>
            <p>Learning records will appear only after real activity is saved.</p>
          </div>


        <div className="brand-points">

          <span>
            ♧ A path shaped by your syllabus
          </span>

          <span>
            ⌁ Practice informed by recent performance
          </span>

          <span>
            ♙ Clear learning progress
          </span>

        </div>

      </div>

    </div>

  );

}


/* =========================================================
   LOGIN
========================================================= */

function Login() {

  const navigate = useNavigate();
  const [searchParams] = useSearchParams();

  const [role, setRole] = useState(() =>
    searchParams.get("role") === "teacher" ? "teacher" : "student"
  );

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleLogin(e) {

    e.preventDefault();
    setError("");
    setLoading(true);

    try {
      const response = await authAPI.login({ email, password, role });
      const { access_token: accessToken, user } = response.data.data;

      localStorage.setItem("skillquest_token", accessToken);
      localStorage.setItem("skillquest_role", user.role);
      navigate(user.role === "teacher" ? "/teacher" : "/student");
    } catch (requestError) {
      setError(
        requestError.response?.data?.message ||
          "Unable to sign in. Check the API connection and try again."
      );
    } finally {
      setLoading(false);
    }

  }


  return (

    <div className="auth-screen">

      <AuthBrand />


      <div className="auth-right">

        <form
          className="auth-form"
          onSubmit={handleLogin}
        >

          <span className="back-text">
            ← Back to site
          </span>


          <h1>
            {role === "teacher" ? "Teacher sign in." : "Welcome back."}
          </h1>

          <p className="auth-subtitle">
            Your next chapter is waiting.
            Sign in to continue your
            placement preparation.
          </p>


          <div className="role-switch">

            <button
              type="button"
              aria-pressed={role === "student"}
              className={
                role === "student"
                  ? "selected"
                  : ""
              }
              onClick={() =>
                setRole("student")
              }
            >
              Student Login
            </button>


            <button
              type="button"
              aria-pressed={role === "teacher"}
              className={
                role === "teacher"
                  ? "selected"
                  : ""
              }
              onClick={() =>
                setRole("teacher")
              }
            >
              Teacher Login
            </button>

          </div>


          <label>
            College email
          </label>

          <input
            type="email"
            required
            autoComplete="email"
            placeholder="your.email@college.edu"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />


          <label>
            Password
          </label>

          <input
            type="password"
            required
            autoComplete="current-password"
            placeholder="••••••••••"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
          />


          <div className="remember-row">

            <span>
              ☑ Remember me
            </span>

            <button type="button">
              Forgot password?
            </button>

          </div>


          {error && <p className="auth-error" role="alert">{error}</p>}

          <button
            className="main-btn"
            type="submit"
            disabled={loading}
          >
            {loading ? "Signing in..." : "Sign in →"}
          </button>


          <div className="divider">
            <span>or</span>
          </div>


          <button
            className="google-btn"
            type="button"
          >
            G &nbsp; Continue with Google
          </button>


          <p className="auth-bottom">

            New to SkillQuest?

            <button
              type="button"
              onClick={() =>
                navigate("/register")
              }
            >
              Create an account →
            </button>

          </p>

        </form>

      </div>

    </div>

  );

}


/* =========================================================
   REGISTER
========================================================= */

function Register() {

  const navigate = useNavigate();

  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(e) {

    e.preventDefault();
    setError("");

    if (password !== confirmPassword) {
      setError("The passwords do not match.");
      return;
    }

    setLoading(true);
    try {
      const response = await authAPI.register({ name, email, password });
      const { access_token: accessToken, user } = response.data.data;

      localStorage.setItem("skillquest_token", accessToken);
      localStorage.setItem("skillquest_role", user.role);
      navigate("/student");
    } catch (requestError) {
      setError(
        requestError.response?.data?.message ||
          "Unable to create an account. Check the API connection and try again."
      );
    } finally {
      setLoading(false);
    }

  }


  return (

    <div className="auth-screen">

      <AuthBrand />


      <div className="auth-right">

        <form
          className="auth-form register"
          onSubmit={submit}
        >

          <button
            type="button"
            className="back-button"
            onClick={() =>
              navigate("/login")
            }
          >
            ← Back to sign in
          </button>


          <h1>
            Start your next chapter.
          </h1>


          <p className="auth-subtitle">
            Create your account and build
            your interview path.
          </p>


          <div className="role-switch">

            <button
              type="button"
              className="selected"
              aria-pressed="true"
            >
              🎓 Student
            </button>

            <button
              type="button"
              title="Teacher accounts must be created locally before sign in."
              onClick={() => navigate("/login?role=teacher")}
            >
              Teacher Login
            </button>

          </div>


          <label>
            Full name
          </label>

          <input
            required
            autoComplete="name"
            placeholder="Your full name"
            value={name}
            onChange={(event) => setName(event.target.value)}
          />


          <label>
            College email
          </label>

          <input
            required
            type="email"
            autoComplete="email"
            placeholder="your.email@college.edu"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />


          <div className="two-columns">

            <div>

              <label>
                Password
              </label>

              <input
                required
                type="password"
                autoComplete="new-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />

            </div>


            <div>

              <label>
                Confirm password
              </label>

              <input
                required
                type="password"
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(event) => setConfirmPassword(event.target.value)}
              />

            </div>

          </div>


          <label className="check-label">

            <input
              type="checkbox"
              required
            />

            I agree to the Terms of use
            and Privacy policy.

          </label>


          {error && <p className="auth-error" role="alert">{error}</p>}

          <button
            className="main-btn"
            type="submit"
            disabled={loading}
          >
            {loading ? "Creating account..." : "Create account →"}
          </button>


          <p className="auth-bottom">

            Already have an account?

            <button
              type="button"
              onClick={() =>
                navigate("/login")
              }
            >
              Sign in →
            </button>

          </p>

        </form>

      </div>

    </div>

  );

}


/* =========================================================
   STUDENT LAYOUT
========================================================= */

function StudentLayout() {

  return (

    <div className="application">

      <StudentSidebar />

      <div className="application-main">

        <Topbar />

        <main className="content">

          <Outlet />

        </main>

        <footer>
          SkillQuest · Learn. Play.
          Improve. Master.
        </footer>

      </div>

    </div>

  );

}


/* =========================================================
   SIDEBAR
========================================================= */

function StudentSidebar() {

  return (

    <aside className="student-sidebar">

      <Logo />


      <div className="workspace">

        <small>
          STUDENT WORKSPACE
        </small>

        <strong>
          SkillQuest workspace
        </strong>

        <span>
          ⌄
        </span>

      </div>


      <nav>

        <NavLink
          to="/student"
          end
        >
          <span>▦</span>
          Overview
        </NavLink>


        <NavLink to="/student/syllabus">
          <span>▤</span>
          My syllabus
        </NavLink>


        <NavLink to="/student/subjects">
          <span>⌁</span>
          Learning quests
        </NavLink>


        <NavLink to="/student/analytics">
          <span>⌁</span>
          My analytics
        </NavLink>

      </nav>


      <div className="track-box">

        <small>
          YOUR LEARNING TRACK
        </small>

        <strong>
          Technical interview readiness
        </strong>

        <span>
          4 starting subjects · no syllabus yet
        </span>

      </div>


      <div className="sidebar-bottom">

        <span>
          Help & resources
        </span>

        <span>
          Settings
        </span>

      </div>

    </aside>

  );

}


/* =========================================================
   TOPBAR
========================================================= */

function Topbar() {
  const navigate = useNavigate();

  function handleLogout() {
    localStorage.removeItem("skillquest_token");
    localStorage.removeItem("skillquest_role");
    navigate("/login", { replace: true });
  }

  return (

    <header className="topbar">

      <strong>
        SkillQuest workspace
      </strong>


      <div className="top-actions">

        <button>
          ⌕
        </button>

        <button>
          ♧
        </button>

        <div className="avatar">
          U
        </div>

        <span>
          Account
        </span>

        <button
          className="logout-button"
          type="button"
          onClick={handleLogout}
        >
          Sign out
        </button>

      </div>

    </header>

  );

}


/* =========================================================
   PAGE HEADER
========================================================= */

function PageHeader({
  eyebrow,
  title,
  description
}) {

  return (

    <div className="page-title">

      <div>

        <span className="eyebrow">
          {eyebrow}
        </span>

        <h1>
          {title}
        </h1>

        <p>
          {description}
        </p>

      </div>

    </div>

  );

}


/* =========================================================
   SUBJECT CATALOG
========================================================= */

function SubjectCatalog({ compact = false }) {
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
          setError(
            requestError.response?.data?.message ||
              "Unable to load subjects. Please try again."
          );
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

  if (error) {
    return <p className="auth-error" role="alert">{error}</p>;
  }

  const cardClass = compact ? "subject-tile" : "large-subject";
  return (
    <div className={compact ? "subject-grid" : "four-subjects"}>
      {subjects.map((subject) => (
        <button
          className={cardClass}
          key={subject.id}
          type="button"
          onClick={() => navigate(`/student/subject/${subject.id}`)}
        >
          <div className={compact ? "subject-icon" : "large-subject-icon"}>
            {subject.code.slice(0, 2)}
          </div>
          <strong>{subject.name}</strong>
          {!compact && <p>{subject.domain || "Technical interview preparation"}</p>}
          <span className={compact ? "subject-status" : undefined}>
            {subject.latest_syllabus
              ? `Syllabus ${subject.latest_syllabus.status}`
              : "No syllabus yet"}
          </span>
        </button>
      ))}
      {subjects.length === 0 && (
        <EmptyState title="No subjects are configured" description="The subject catalog is empty. Apply the latest database migration." />
      )}
    </div>
  );
}


/* =========================================================
   DASHBOARD
========================================================= */

function Dashboard() {
  const navigate = useNavigate();

  return (

    <>

      <div className="page-title">

        <div>

          <span className="eyebrow">
            YOUR PREPARATION, IN FOCUS
          </span>

          <h1>
            Your preparation starts here.
          </h1>

          <p>
            Your learning activity appears here after real learning data is recorded.
          </p>

        </div>


        <button
          className="outline-btn"
          onClick={() =>
            navigate("/student/subjects")
          }
        >
          ⌁ View learning path
        </button>

      </div>


      <PageHeader
        eyebrow="STARTING SUBJECTS"
        title="Choose a subject."
        description="Choose one of the four core subjects to add your syllabus."
      />

      <SubjectCatalog compact />

      <EmptyState
        title="No learning activity yet"
        description="Progress and analytics stay empty until real activity is recorded."
        actionLabel="Open My Syllabus"
        onAction={() => navigate("/student/syllabus")}
      />

    </>

  );

}


/* =========================================================
   SUBJECT LIST
========================================================= */

function Subjects() {
  return (
    <>
      <PageHeader
        eyebrow="YOUR LEARNING PATH"
        title="Choose your subject."
        description="Choose one of the four core subjects to add your syllabus."
      />
      <SubjectCatalog />
    </>
  );
}


/* =========================================================
   SUBJECT UNITS
========================================================= */

function SubjectUnits() {
  const { subjectId } = useParams();
  const navigate = useNavigate();
  const [subject, setSubject] = useState(null);
  const [units, setUnits] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    Promise.all([subjectsAPI.get(subjectId), subjectsAPI.getUnits(subjectId)])
      .then(([subjectResponse, unitsResponse]) => {
        if (!active) return;
        setSubject(subjectResponse.data.data);
        setUnits(unitsResponse.data.data);
      })
      .catch((requestError) => {
        if (active) {
          setError(
            requestError.response?.data?.message ||
              "Unable to load this subject."
          );
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [subjectId]);

  if (loading) {
    return <div className="auth-checking" role="status">Loading subject...</div>;
  }

  return (
    <>
      <PageHeader
        eyebrow={`${subject?.code || "SUBJECT"} · SUBJECT`}
        title={subject?.name || "Subject not found"}
        description="Only this student's saved syllabus and extracted structure appear here."
      />
      {error ? (
        <p className="auth-error" role="alert">{error}</p>
      ) : subject?.latest_syllabus ? (
        <section className="subject-syllabus-panel">
          <span className="eyebrow">LATEST SYLLABUS</span>
          <h2>{subject.latest_syllabus.file_name}</h2>
          <p>File status: {subject.latest_syllabus.status}</p>
          <p>Analysis status: {subject.latest_syllabus.analysis_status}</p>
          {(subject.latest_syllabus.error_message || subject.latest_syllabus.analysis_error) && (
            <p className="auth-error">{subject.latest_syllabus.error_message || subject.latest_syllabus.analysis_error}</p>
          )}
          <button
            className="outline-btn"
            type="button"
            onClick={() => navigate(`/student/syllabus?subjectId=${subject.id}`)}
          >
            View My Syllabus
          </button>
          {units.length === 0 ? (
            <EmptyState
              title="No units available yet"
              description="Use the explicit Analyze with Gemini action in My Syllabus after configuring the API key. No units are invented."
              actionLabel="Open My Syllabus"
              onAction={() => navigate(`/student/syllabus?subjectId=${subject.id}`)}
            />
          ) : (
            <div className="quest-map">
              <div className="quest-map-intro">
                <div>
                  <span className="quest-map-kicker">CAMPAIGN MAP · {subject.code}</span>
                  <h2>Your unit questline</h2>
                  <p>Choose a ready stage. Clear either quiz to open the next unit.</p>
                </div>
                <div className="quest-map-count" aria-label={`${units.length} units`}>
                  <strong>{String(units.length).padStart(2, "0")}</strong>
                  <span>STAGES</span>
                </div>
              </div>

              <div className="real-unit-list quest-stage-list">
                {units.map((unit) => {
                  const stageState = unit.unit_complete
                    ? "complete"
                    : unit.levels.some((level) => level.status === "unlocked")
                      ? "ready"
                      : "locked";

                  return (
                    <article className={`real-unit quest-stage ${stageState}`} key={unit.id}>
                      <div className="quest-stage-heading">
                        <span className="quest-stage-marker" aria-hidden="true">
                          {stageState === "complete" ? "✓" : stageState === "ready" ? "✦" : "⌑"}
                        </span>
                        <div className="quest-stage-title">
                          <span className="quest-stage-kicker">STAGE {String(unit.unit_no).padStart(2, "0")}</span>
                          <h2>{unit.title}</h2>
                          <p>{unit.topics.length} subtopics · {unit.has_coding ? "Coding MCQs" : "Theory MCQs"}</p>
                        </div>
                        <span className={`quest-stage-badge ${stageState}`}>
                          {stageState === "complete" ? "CLEARED" : stageState === "ready" ? "READY TO PLAY" : "LOCKED"}
                        </span>
                      </div>

                      <ul className="real-topic-list quest-topic-list">
                        {unit.topics.map((topic) => (
                          <li key={topic.id}>
                            <span className="quest-topic-name">{topic.name}</span>
                            <small>
                              {topic.bank_status} · {topic.generated_count}/{topic.target_count}
                              {topic.needs_revision && <span className="needs-revision-label">Needs Revision</span>}
                            </small>
                          </li>
                        ))}
                      </ul>

                      <div className="real-level-list quest-quiz-list">
                        {unit.levels.map((level) => (
                          <button
                            className={`quest-quiz-node ${level.status}`}
                            type="button"
                            key={level.id}
                            disabled={level.status === "locked"}
                            onClick={() => navigate(`/student/level/${level.id}`)}
                          >
                            <span className="quest-quiz-glyph" aria-hidden="true">
                              {level.status === "passed" ? "★" : level.status === "locked" ? "⌑" : "▶"}
                            </span>
                            <span className="quest-quiz-copy">
                              <strong>{level.quiz_label || level.title}</strong>
                              <small>{level.status === "passed" ? "CLEARED" : level.status === "locked" ? "LOCKED" : "READY"} · {level.available_questions} unseen MCQs</small>
                            </span>
                            <span className="quest-quiz-action">
                              {level.status === "passed" ? "REPLAY" : level.status === "locked" ? "LOCKED" : "PLAY QUEST →"}
                            </span>
                          </button>
                        ))}
                      </div>

                      {!unit.unit_complete && (
                        <p className="syllabus-processing-note quest-rule">
                          Earn 70% in Quiz A or Quiz B to clear this stage and unlock the next.
                        </p>
                      )}
                    </article>
                  );
                })}
              </div>
            </div>
          )}
        </section>
      ) : subject ? (
        <EmptyState
          title="No syllabus for this subject"
          description="Upload your syllabus to start building this subject's learning path."
          actionLabel="Upload syllabus"
          onAction={() => navigate(`/student/syllabus?subjectId=${subject.id}`)}
        />
      ) : null}
    </>
  );
}


/* =========================================================
   LEVEL SETUP
========================================================= */

function LevelSetup() {
  const { levelId } = useParams();
  const navigate = useNavigate();
  const [level, setLevel] = useState(null);
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    levelsAPI.get(levelId)
      .then((response) => {
        if (active) setLevel(response.data.data);
      })
      .catch((requestError) => {
        if (active) setError(requestError.response?.data?.message || "Unable to load level.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [levelId]);

  async function startRun() {
    setError("");
    setStarting(true);
    try {
      const response = await levelsAPI.start(levelId, {});
      navigate(`/student/quiz/${levelId}?runId=${response.data.data.run_id}`);
    } catch (requestError) {
      setError(requestError.response?.data?.message || "This run could not be started.");
    } finally {
      setStarting(false);
    }
  }

  if (loading) {
    return <div className="auth-checking" role="status">Loading level data...</div>;
  }
  if (!level) {
    return <EmptyState title="Level unavailable" description={error || "This level does not exist in your syllabus."} />;
  }

  return (
    <>
      <PageHeader
        eyebrow={`UNIT ${level.unit_no} · ${level.quiz_label || "MCQ QUIZ"}`}
        title={level.quiz_label || level.title}
        description="This quiz contains 25 MCQs. Passing either quiz in the unit with at least 70% unlocks the next unit."
      />
      {error && <p className="auth-error" role="alert">{error}</p>}
      <div className="ai-info">
        <div>
          <strong>Mixed difficulty plan · 25 questions</strong>
          <p>8 Easy · 11 Moderate · 6 Hard. If a planned difficulty has no unseen saved MCQ, the quiz uses the nearest available difficulty and reports the shortage.</p>
          <p>{level.available_questions} unseen saved MCQs are available. Gameplay uses stored questions only.</p>
        </div>
      </div>
      {level.status === "locked" && (
        <EmptyState title="Quiz locked" description="Pass either quiz in the previous unit with at least 70% to unlock this unit." />
      )}
      {level.available_questions < 25 && (
        <EmptyState
          eyebrow="QUESTION BANK NOT READY"
          title="Not enough unseen questions yet"
          description={`Need 25 unseen saved MCQs to start this quiz; ${level.available_questions} are currently available. No run was created.`}
        />
      )}
      <div className="setup-footer">
        <span>25 questions · mixed difficulty</span>
        <button
          className="main-btn"
          type="button"
          disabled={starting || level.status === "locked" || level.available_questions < 25}
          onClick={startRun}
        >
          {starting ? "Starting..." : `Start ${level.quiz_label || "quiz"}`}
        </button>
      </div>
    </>
  );
}


/* =========================================================
   DIFFICULTY OPTION
========================================================= */

function DifficultyOption({
  title,
  description,
  active,
  onClick,
  color
}) {

  return (

    <button
      className={
        `difficulty-option ${
          active
            ? "active"
            : ""
        }`
      }
      onClick={onClick}
    >

      <div
        className={
          `difficulty-dot ${color}`
        }
      />


      <div>

        <strong>
          {title}
        </strong>

        <span>
          {description}
        </span>

      </div>


      <div className="check">

        {
          active
            ? "✓"
            : ""
        }

      </div>

    </button>

  );

}


/* =========================================================
   QUIZ
========================================================= */

function RunResults() {
  const { runId } = useParams();
  const [run, setRun] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    runsAPI.get(runId)
      .then((response) => {
        if (active) setRun(response.data.data);
      })
      .catch((requestError) => {
        if (active) setError(requestError.response?.data?.message || "Unable to load run results.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [runId]);

  if (loading) {
    return <div className="auth-checking" role="status">Loading run results...</div>;
  }
  if (!run) {
    return <EmptyState title="Results unavailable" description={error || "No saved run was found for this account."} />;
  }

  return (
    <>
      <PageHeader
        eyebrow="RUN RESULTS"
        title="Run status"
        description="Only values saved for this run are shown."
      />
      <section className="subject-syllabus-panel">
        <p>Status: {run.status}</p>
        <p>{run.quiz_label || "Quiz"}</p>
        <p>Answered: {run.answered_count} / {run.question_count}</p>
        <p>Correct answers: {run.correct_count}</p>
        <p>Score: {Number(run.score_pct || 0).toFixed(1)}%</p>
        {run.status === "passed" ? <p>XP earned: {run.xp_earned}</p> : <p>Pass mark: 70% — try again with fresh questions.</p>}
        {run.result?.unit_complete && <p>Unit quiz requirement complete. The next unit is unlocked.</p>}
      </section>
    </>
  );
}


/* =========================================================
   SYLLABUS
========================================================= */

function Syllabus() {
  return (
    <>
      <PageHeader
        eyebrow="MY SYLLABUS"
        title="Your syllabus. Your starting point."
        description="Syllabus ingestion is not enabled yet. No documents, units, or topics are stored for this account."
      />
      <EmptyState
        title="No syllabus uploaded"
        description="This page will accept a real syllabus when the syllabus phase is implemented."
      />
    </>
  );
}


/* =========================================================
   ANALYTICS STAT
========================================================= */

function AnalyticsStat({
  label,
  value,
  note
}) {

  return (

    <div className="analytics-stat">

      <span>
        {label}
      </span>

      <strong>
        {value}
      </strong>

      <small>
        {note}
      </small>

    </div>

  );

}


/* =========================================================
   TEACHER DASHBOARD
========================================================= */

function TeacherDashboard() {
  const navigate = useNavigate();
  const [analytics, setAnalytics] = useState(null);
  const [analyticsError, setAnalyticsError] = useState("");
  const [analyticsLoading, setAnalyticsLoading] = useState(true);

  useEffect(() => {
    let active = true;
    analyticsAPI.teacher()
      .then((response) => {
        if (active) setAnalytics(response.data.data);
      })
      .catch((requestError) => {
        if (active) setAnalyticsError(requestError.response?.data?.message || "Unable to load teacher analytics.");
      })
      .finally(() => {
        if (active) setAnalyticsLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  function handleLogout() {
    localStorage.removeItem("skillquest_token");
    localStorage.removeItem("skillquest_role");
    navigate("/login", { replace: true });
  }

  const summary = analytics?.summary || {};
  const students = analytics?.students || [];
  const performance = analytics?.performance || [];
  const revisionRows = analytics?.needs_revision || [];
  const riskModel = analytics?.ml?.revision_risk;
  const clusterModel = analytics?.ml?.performance_clusters;
  const pct = (value) => value == null ? "—" : `${Number(value).toFixed(1)}%`;
  const difficultyText = (row) => ["easy", "moderate", "hard"].map((difficulty) => {
    const item = row.difficulty_breakdown[difficulty];
    const label = difficulty[0].toUpperCase() + difficulty.slice(1);
    return `${label}: ${item.correct_answers} correct, ${item.incorrect_answers} wrong, ${item.timeouts} timeout (${pct(item.accuracy_pct)})`;
  }).join(" · ");


  return (

    <div className="teacher-page">

      <header className="teacher-top">

        <Logo />


        <div>

          <span>
            Teacher workspace
          </span>

          <strong>
            Placement preparation
          </strong>

        </div>

        <button
          className="logout-button"
          type="button"
          onClick={handleLogout}
        >
          Sign out
        </button>

      </header>


      <main className="teacher-content">

        <PageHeader
          eyebrow="TEACHER DASHBOARD"
          title="Class learning overview."
          description="Performance summaries come from saved student attempts and quiz runs."
        />

        {analyticsError && <p className="auth-error" role="alert">{analyticsError}</p>}


        <div className="teacher-stats">

          <AnalyticsStat
            label="STUDENTS"
            value={analyticsLoading ? "…" : summary.student_count || 0}
            note="Student accounts"
          />

          <AnalyticsStat
            label="CLASS ACCURACY"
            value={pct(summary.accuracy_pct)}
            note={`${summary.correct_answers || 0} correct of ${summary.question_attempts || 0} evaluated MCQs`}
          />

          <AnalyticsStat
            label="QUIZ ATTEMPTS"
            value={summary.quiz_attempts || 0}
            note={`${summary.passed_quiz_attempts || 0} passed · ${summary.failed_quiz_attempts || 0} failed`}
          />

          <AnalyticsStat
            label="FLAGGED AREAS"
            value={summary.needs_revision_count || 0}
            note="Student subtopics needing revision"
          />

        </div>


        <section className="white-card teacher-ml-summary">
          <div className="card-heading">
            <span>ML ESTIMATES</span>
            <p>Predictions are separate from actual attempt counts and the rule-based Needs Revision status. Clusters describe observed patterns; they are not diagnoses.</p>
          </div>
          <div className="teacher-ml-status-grid">
            <div>
              <strong>Revision-risk Logistic Regression</strong>
              {riskModel?.status === "ready" ? (
                <>
                  <p>{riskModel.message}</p>
                  <small>Grouped holdout evaluation: {riskModel.evaluation.test_groups} groups / {riskModel.evaluation.test_samples} snapshots · accuracy {pct(Number(riskModel.evaluation.accuracy) * 100)} · precision {pct(Number(riskModel.evaluation.precision) * 100)} · recall {pct(Number(riskModel.evaluation.recall) * 100)} · F1 {pct(Number(riskModel.evaluation.f1) * 100)} · ROC AUC {riskModel.evaluation.roc_auc == null ? "—" : Number(riskModel.evaluation.roc_auc).toFixed(3)} · Brier {Number(riskModel.evaluation.brier_score).toFixed(3)}</small>
                </>
              ) : <p>{riskModel?.message || "Waiting for analytics data."}</p>}
            </div>
            <div>
              <strong>K-Means performance patterns</strong>
              <p>{clusterModel?.message || "Waiting for analytics data."}</p>
              {clusterModel?.status === "ready" && <small>{clusterModel.cluster_count} clusters across {clusterModel.eligible_group_count} eligible student-subtopic histories · silhouette {Number(clusterModel.silhouette).toFixed(3)}</small>}
            </div>
          </div>
        </section>


        <section className="white-card teacher-table">
          <div className="card-heading">
            <span>STUDENT PERFORMANCE</span>
            <p>Quiz outcomes, score averages and Needs Revision counts</p>
          </div>
          <div className="teacher-table-scroll">
            <table>
              <thead>
                <tr><th>Student</th><th>Question accuracy</th><th>Quiz attempts</th><th>Average score</th><th>Passed / failed</th><th>Needs Revision</th></tr>
              </thead>
              <tbody>
                {analyticsLoading ? <tr><td colSpan="6">Loading student performance...</td></tr> : students.length === 0 ? (
                  <tr><td colSpan="6">No student accounts are available.</td></tr>
                ) : students.map((student) => (
                  <tr key={student.student_id}>
                    <td>{student.student_name}</td>
                    <td>{pct(student.accuracy_pct)}</td>
                    <td>{student.quiz_attempts}</td>
                    <td>{pct(student.average_quiz_score_pct)}</td>
                    <td>{student.passed_quiz_attempts} / {student.failed_quiz_attempts}</td>
                    <td>{student.needs_revision_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="white-card teacher-table">
          <div className="card-heading">
            <span>SUBJECT, UNIT AND SUBTOPIC PERFORMANCE</span>
            <p>Tab-switch counts are observations only, never evidence of cheating.</p>
          </div>
          <div className="teacher-table-scroll">
            <table>
              <thead>
                <tr><th>Student</th><th>Subject</th><th>Unit</th><th>Subtopic</th><th>Correct / wrong / timeouts</th><th>Easy / Moderate / Hard outcomes</th><th>Quiz scores and outcomes</th><th>Hints</th><th>Tab switches</th><th>Revision risk (ML)</th><th>Performance pattern (ML)</th></tr>
              </thead>
              <tbody>
                {analyticsLoading ? <tr><td colSpan="11">Loading subtopic performance...</td></tr> : performance.length === 0 ? (
                  <tr><td colSpan="11">No evaluated question attempts are available.</td></tr>
                ) : performance.map((row) => (
                  <tr key={`${row.student_id}-${row.subject_id}-${row.unit_id}-${row.topic_bank_id}`}>
                    <td>{row.student_name}</td>
                    <td>{row.subject}</td>
                    <td>{row.unit_no}. {row.unit}</td>
                    <td>{row.subtopic}{row.needs_revision && <span className="needs-revision-label">Needs Revision</span>}</td>
                    <td>{row.correct_answers} / {row.incorrect_answers} / {row.timeouts}<small>Accuracy {pct(row.accuracy_pct)}</small></td>
                    <td><small>{difficultyText(row)}</small></td>
                    <td>{row.quiz_runs.length === 0 ? "No quiz run" : row.quiz_runs.map((run) => (
                      <small key={run.run_id}>{run.quiz_label}: {run.status} - {pct(run.score_pct)}</small>
                    ))}</td>
                    <td>{row.hint_usage_count}</td>
                    <td>{row.tab_switch_count}<small>Observation only</small></td>
                    <td>{row.revision_risk_prediction?.status === "available" ? (
                      <><strong>{row.revision_risk_prediction.category} · {pct(Number(row.revision_risk_prediction.probability) * 100)}</strong><small>Logistic Regression estimate</small></>
                    ) : <small>{row.revision_risk_prediction?.message || "Insufficient data"}</small>}</td>
                    <td>{row.performance_cluster?.status === "available" ? (
                      <><strong>Pattern {row.performance_cluster.cluster_id}: {row.performance_cluster.label}</strong><small>{row.performance_cluster.explanation}</small></>
                    ) : <small>{row.performance_cluster?.explanation || "Insufficient data"}</small>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="white-card teacher-table">
          <div className="card-heading">
            <span>NEEDS REVISION</span>
            <p>Subtopics with five or more distinct incorrect questions</p>
          </div>
          <table>
            <thead>
              <tr><th>Student</th><th>Subtopic</th><th>Distinct wrong questions</th><th>Status</th></tr>
            </thead>
            <tbody>
              {analyticsLoading ? (
                <tr><td colSpan="4">Loading revision flags…</td></tr>
              ) : revisionRows.length === 0 ? (
                <tr><td colSpan="4">No subtopics currently meet the threshold.</td></tr>
              ) : revisionRows.map((row) => (
                <tr key={`${row.student_id}-${row.topic_bank_id}`}>
                  <td>{row.student_name}</td>
                  <td>{row.subtopic}</td>
                  <td>{row.incorrect_distinct_questions}</td>
                  <td>{row.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

      </main>

    </div>

  );

}


export default App;
