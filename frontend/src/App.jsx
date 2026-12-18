import {
  useEffect,
  useState
} from "react";

import {
  Navigate,
  Route,
  Routes,
  Link,
  useNavigate,
  useParams,
  useSearchParams
} from "react-router-dom";

import { analyticsAPI, authAPI, levelsAPI, runsAPI, subjectsAPI } from "./services/api";
import EmptyState from "./components/EmptyState";
import StudentLayout from "./layouts/StudentLayout";
import MySyllabus from "./pages/MySyllabus";
import UnitDetail from "./pages/UnitDetail";
import LearningQuests from "./pages/LearningQuests";
import QuizScreen from "./pages/QuizScreen";
import StudentAnalytics from "./pages/Analytics";
import TeacherAnalytics from "./pages/TeacherAnalytics";
import ActivityIcon from "./components/ActivityIcon";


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

      <Route path="/account-recovery" element={<AccountRecovery />} />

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
          path="quests"
          element={<LearningQuests />}
        />

        <Route
          path="subject/:subjectId"
          element={<SubjectUnits />}
        />

        <Route
          path="unit/:unitId"
          element={<UnitDetail />}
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
            <TeacherAnalytics />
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

            <button type="button" onClick={() => navigate("/account-recovery")}>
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

function AccountRecovery() {
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(event) {
    event.preventDefault();
    setError("");
    setMessage("");
    if (password !== confirmPassword) {
      setError("The passwords do not match.");
      return;
    }
    setLoading(true);
    try {
      const response = await authAPI.resetPassword({
        email,
        new_password: password,
        confirm_new_password: confirmPassword,
      });
      setMessage(response.data.message || "Password updated. You can sign in now.");
      setPassword("");
      setConfirmPassword("");
    } catch (requestError) {
      setError(requestError.response?.data?.message || "Unable to reset the password.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="auth-screen">
      <AuthBrand />
      <div className="auth-right">
        <form className="auth-form" aria-labelledby="recovery-title" onSubmit={submit}>
          <button type="button" className="back-text" onClick={() => navigate("/login")}>← Back to sign in</button>
          <h1 id="recovery-title">Reset your password.</h1>
          <p className="auth-subtitle">Enter your registered email and choose a new password. Password reset is available while the API is running locally in development mode.</p>
          <label>Registered email</label>
          <input type="email" required autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} />
          <label>New password</label>
          <input type="password" required minLength={8} maxLength={72} autoComplete="new-password" value={password} onChange={(event) => setPassword(event.target.value)} />
          <label>Confirm new password</label>
          <input type="password" required minLength={8} maxLength={72} autoComplete="new-password" value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)} />
          {error && <p className="auth-error" role="alert">{error}</p>}
          {message && <p className="auth-success" role="status">{message}</p>}
          <button className="main-btn" type="submit" disabled={loading}>{loading ? "Updating password..." : "Reset password →"}</button>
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
  const [role, setRole] = useState("student");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(e) {

    e.preventDefault();
    setError("");
    setSuccess("");

    if (password !== confirmPassword) {
      setError("The passwords do not match.");
      return;
    }

    setLoading(true);
    try {
      const response = await authAPI.register({
        name,
        email,
        password,
        confirm_password: confirmPassword,
        role,
      });
      setSuccess(response.data.message || "Account created successfully. Sign in to continue.");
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
              className={role === "student" ? "selected" : ""}
              aria-pressed={role === "student"}
              onClick={() => setRole("student")}
            >
              🎓 Student
            </button>

            <button
              type="button"
              className={role === "teacher" ? "selected" : ""}
              aria-pressed={role === "teacher"}
              onClick={() => setRole("teacher")}
            >
              Teacher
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
          {success && <p className="auth-success" role="status">{success}</p>}

          <button
            className="main-btn"
            type="submit"
            disabled={loading}
          >
            {loading ? "Creating account..." : success ? "Create another account" : "Create account →"}
          </button>


          <p className="auth-bottom">

              Already have an account?

            <button
              type="button"
              onClick={() => navigate(`/login?role=${role}`)}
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

  const cardClass = compact ? "student-course-card" : "large-subject";
  return (
    <div className={compact ? "student-course-grid" : "four-subjects"}>
      {subjects.map((subject) => (
        <button
          className={cardClass}
          key={subject.id}
          type="button"
          onClick={() => navigate(`/student/syllabus?subjectId=${subject.id}`)}
        >
          {compact ? (
            <>
              <span className="student-course-code">{(subject.code || subject.name || "SQ").slice(0, 2).toUpperCase()}</span>
              <span className="student-course-copy">
                <small>SUBJECT</small>
                <strong>{subject.name}</strong>
                <span>{subject.domain || "Technical interview preparation"}</span>
              </span>
              <span className="student-course-status">
                {subject.latest_syllabus ? `Syllabus ${subject.latest_syllabus.status}` : "No syllabus yet"}
              </span>
              <span className="student-course-arrow" aria-hidden="true">↗</span>
            </>
          ) : (
            <>
              <div className="large-subject-icon">{(subject.code || subject.name || "SQ").slice(0, 2)}</div>
              <strong>{subject.name}</strong>
              <p>{subject.domain || "Technical interview preparation"}</p>
              <span>{subject.latest_syllabus ? `Syllabus ${subject.latest_syllabus.status}` : "No syllabus yet"}</span>
            </>
          )}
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
  const [activity, setActivity] = useState({ status: "loading", summary: null, totalXp: null, errorMessage: "" });

  useEffect(() => {
    let active = true;
    Promise.allSettled([analyticsAPI.student(), authAPI.me()]).then(([analyticsResult, accountResult]) => {
      if (!active) return;
      setActivity({
        status: analyticsResult.status === "fulfilled" ? "ready" : "error",
        summary: analyticsResult.status === "fulfilled"
          ? analyticsResult.value.data.data.summary
          : null,
        totalXp: accountResult.status === "fulfilled"
          ? accountResult.value.data.data.total_xp
          : null,
        errorMessage: analyticsResult.status === "rejected"
          ? analyticsResult.reason.response?.data?.message || analyticsResult.reason.message || "Saved learning activity is temporarily unavailable."
          : "",
      });
    });
    return () => { active = false; };
  }, []);

  return (
    <div className="student-dashboard-page">
      <section className="student-welcome-panel">
        <div className="student-welcome-copy">
          <span className="student-kicker">YOUR LEARNING SPACE</span>
          <h1>Build skills that move you forward.</h1>
          <p>Choose a subject, add your syllabus, and turn your preparation into steady progress.</p>
          <button type="button" className="student-hero-button" onClick={() => navigate("/student/subjects")}>
            Explore learning paths <span aria-hidden="true">→</span>
          </button>
        </div>
        <div className="student-welcome-art" aria-hidden="true">
          <div className="student-welcome-orbit student-welcome-orbit-one" />
          <div className="student-welcome-orbit student-welcome-orbit-two" />
          <span className="student-welcome-monogram">SQ</span>
          <span className="student-welcome-caption">LEARN · PRACTICE · GROW</span>
        </div>
      </section>

      <section className="student-dashboard-section" aria-labelledby="student-subjects-title">
        <div className="student-section-heading">
          <div>
            <span className="student-kicker">START WITH A SUBJECT</span>
            <h2 id="student-subjects-title">Choose your next focus</h2>
            <p>Your syllabus gives each subject a learning path.</p>
          </div>
          <button type="button" className="student-text-link" onClick={() => navigate("/student/subjects")}>
            Browse all subjects <span aria-hidden="true">↗</span>
          </button>
        </div>
        <SubjectCatalog compact />
      </section>

      {activity.status === "loading" ? (
        <div className="student-loading" role="status">Loading your saved learning activity...</div>
      ) : activity.status === "error" ? (
        <p className="auth-error" role="alert">{activity.errorMessage}</p>
      ) : (
        <section className="student-activity-section" aria-labelledby="student-activity-title">
          <div className="student-activity-heading">
            <div>
              <span className="student-kicker">YOUR ACTIVITY</span>
              <h2 id="student-activity-title">Learning snapshot</h2>
            </div>
            <button className="student-text-link" type="button" onClick={() => navigate("/student/analytics")}>
              Open analytics <span aria-hidden="true">↗</span>
            </button>
          </div>
          <div className="student-kpi-grid">
            <StudentKpi icon="clipboard" label="Quiz attempts" value={activity.summary?.quiz_attempts ?? 0} note="Saved quiz records" />
            <StudentKpi icon="check" label="Passed quizzes" value={activity.summary?.passed_quiz_attempts ?? 0} note="Successfully passed" />
            <StudentKpi icon="clock" label="Not yet passed" value={activity.summary?.failed_quiz_attempts ?? 0} note="Completed without a pass" />
            <StudentKpi icon="star" label="Total XP" value={activity.totalXp} note="Experience points" />
          </div>
          {activity.summary?.quiz_attempts === 0 && (
            <p className="student-activity-empty">No learning activity yet. Upload a syllabus to begin.</p>
          )}
        </section>
      )}
    </div>
  );
}

function StudentKpi({ icon, label, value, note }) {
  return (
    <article className={`student-kpi student-kpi-${icon}`}>
      <div className="student-kpi-label">
        <span className="student-kpi-icon"><ActivityIcon name={icon} /></span>
        <span>{label}</span>
      </div>
      <strong>{value ?? "—"}</strong>
      <small>{note}</small>
    </article>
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
  const [subjectError, setSubjectError] = useState("");
  const [unitsError, setUnitsError] = useState("");

  useEffect(() => {
    let active = true;
    setLoading(true);
    setSubject(null);
    setUnits([]);
    setSubjectError("");
    setUnitsError("");
    Promise.allSettled([subjectsAPI.get(subjectId), subjectsAPI.getUnits(subjectId)])
      .then(([subjectResult, unitsResult]) => {
        if (!active) return;
        if (subjectResult.status === "fulfilled") {
          setSubject(subjectResult.value.data.data);
        } else {
          const requestError = subjectResult.reason;
          setSubjectError(
            requestError.response?.data?.message ||
              requestError.message ||
              "Unable to load this subject."
          );
        }
        if (unitsResult.status === "fulfilled") {
          setUnits(unitsResult.value.data.data);
        } else {
          const requestError = unitsResult.reason;
          setUnitsError(
            requestError.response?.data?.message ||
              requestError.message ||
              "Unable to load this subject's saved units."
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
        title={subject?.name || "Subject unavailable"}
        description="Only this student's saved syllabus and extracted structure appear here."
      />
      {subjectError && <p className="auth-error" role="alert">{subjectError}</p>}
      {subject?.latest_syllabus ? (
        <section className="subject-syllabus-panel">
          <span className="eyebrow">LATEST SYLLABUS</span>
          <h2>{subject.latest_syllabus.file_name}</h2>
          <p>{subject.latest_syllabus.status === "processed" ? "Syllabus text is ready." : subject.latest_syllabus.status === "processing" ? "Syllabus text is being extracted." : "Syllabus text needs attention."}</p>
          <p>{subject.latest_syllabus.analysis_status === "completed" ? "Your units are ready to explore." : subject.latest_syllabus.analysis_status === "running" ? "Syllabus analysis is in progress." : "Analyze this syllabus from My Syllabus to create your learning map."}</p>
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
          {unitsError ? (
            <p className="auth-error" role="alert">{unitsError}</p>
          ) : units.length === 0 ? (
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
                  <p>Complete both sets and score at least 36/50 to open the next unit.</p>
                </div>
                <div className="quest-map-count" aria-label={`${units.length} units`}>
                  <strong>{String(units.length).padStart(2, "0")}</strong>
                  <span>STAGES</span>
                </div>
              </div>

              <div className="real-unit-list quest-stage-list quest-terrain-map">
                {units.map((unit) => {
                  const locked = unit.unit_status
                    ? unit.unit_status === "locked"
                    : !unit.levels.some((level) => ["unlocked", "in_progress", "passed", "completed"].includes(level.status));
                  const allBanksReady = unit.topics.length > 0 && unit.topics.every((topic) => topic.bank_status === "ready");
                  const hasPausedBank = unit.topics.some((topic) => topic.bank_status === "paused");
                  const hasFailedBank = unit.topics.some((topic) => topic.bank_status === "failed");
                  const hasActivePreparation = unit.topics.some((topic) => ["queued", "generating"].includes(topic.bank_status));
                  const stageState = unit.unit_complete || unit.unit_status === "passed"
                    ? "complete"
                    : unit.unit_status === "failed"
                      ? "failed"
                      : unit.unit_status === "in_progress"
                        ? "in_progress"
                        : locked ? "locked" : "ready";
                  const preparationLabel = unit.unit_complete
                    ? "PASSED"
                    : stageState === "in_progress" ? "IN PROGRESS"
                      : stageState === "failed" ? "FAILED · RETAKE AVAILABLE"
                    : locked ? "LOCKED" : hasPausedBank ? "PREPARATION PAUSED"
                      : hasFailedBank ? "NEEDS ATTENTION" : allBanksReady ? "READY TO PLAY"
                        : hasActivePreparation ? "PREPARING" : "PENDING";

                  return (
                    <article className={`real-unit quest-stage ${stageState}`} key={unit.id}>
                      <div className="quest-stage-heading">
                        <span className="quest-stage-marker" aria-hidden="true">
                          {stageState === "complete" ? "✓" : stageState === "failed" ? "!" : stageState === "in_progress" ? "●" : stageState === "ready" ? "✦" : "⌑"}
                        </span>
                        <div className="quest-stage-title">
                          <span className="quest-stage-kicker">STAGE {String(unit.unit_no).padStart(2, "0")}</span>
                          <h2>{unit.title}</h2>
                          <p>{unit.topics.length} subtopics · {unit.has_coding ? "Coding MCQs" : "Theory MCQs"}</p>
                        </div>
                        <span className={`quest-stage-badge ${stageState}`}>
                          {preparationLabel}
                        </span>
                      </div>

                      <ul className="real-topic-list quest-topic-list">
                        {unit.topics.map((topic) => (
                          <li key={topic.id}>
                            <span className="quest-topic-name">{topic.name}</span>
                            <small>
                              {topic.bank_status === "ready" ? "Ready" : topic.bank_status === "queued" ? "Queued" : topic.bank_status === "pending" ? "Pending" : topic.bank_status === "generating" ? "Preparing questions" : topic.bank_status === "paused" ? "Preparation paused" : topic.bank_status === "failed" ? "Needs attention" : "Status unavailable"}
                              {topic.needs_revision && <span className="needs-revision-label">Needs Revision</span>}
                            </small>
                          </li>
                        ))}
                      </ul>

                      <button className="outline-btn quest-view-unit" type="button" onClick={() => navigate(`/student/unit/${unit.id}`)}>
                        View Unit <span aria-hidden="true">→</span>
                      </button>

                      {!unit.unit_complete && (
                        <p className="syllabus-processing-note quest-rule">
                          Complete both 25-question sets and score at least 36/50 to clear this stage and unlock the next.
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
        eyebrow={`UNIT ${level.unit_no} · ${level.set_label || `Set ${level.level_no}`}`}
        title={level.set_label || `Set ${level.level_no}`}
        description="Each set has 25 MCQs. Complete both sets; at least 36 correct answers out of 50 pass the unit assessment."
      />
      {error && <p className="auth-error" role="alert">{error}</p>}
      <div className="ai-info">
        <div>
          <strong>{level.level_no === 1 ? "Set 1 · Easy questions" : "Set 2 · Moderate and Hard questions"} · 25 questions</strong>
          <p>{level.difficulty_mode === "mixed" ? "Mixed mode: 8 Easy · 11 Moderate · 6 Hard target." : level.level_no === 1 ? "Progressive mode: all questions are Easy." : "Progressive mode: 15 Moderate and 10 Hard questions."} If a subtopic lacks an unseen question at its planned difficulty, the closest available difficulty is used.</p>
          <p>{level.available_questions} unseen saved MCQs are available. Gameplay uses stored questions only.</p>
          <p>Hints cost 10 XP each; up to 5 hints are available in each set. Timers: Easy 2 minutes, Moderate 3 minutes, Hard 5 minutes.</p>
          <p><strong>{level.xp_balance ?? 0} XP available.</strong> +10 XP per correct answer; a hint costs 10 XP.</p>
          {level.practice_focus?.length > 0 && <p><strong>Practice focus:</strong> {level.practice_focus.map((topic) => `${topic.name} (${topic.accuracy_pct}%)`).join(", ")}</p>}
        </div>
      </div>
      {level.status === "locked" && (
        <EmptyState title="Set locked" description={level.level_no === 2 ? "Complete all 25 questions in Set 1 to open Set 2. Set 1 does not need an individual pass." : "Complete the previous unit assessment with at least 36/50 to unlock this unit."} />
      )}
      {level.available_questions < level.required_question_count && level.status !== "in_progress" && (
        <EmptyState
          eyebrow="QUESTION BANK NOT READY"
          title="Not enough unseen questions yet"
          description={`Need ${level.required_question_count} unseen saved MCQs for this set; ${level.available_questions} are currently available. No run was created.`}
        />
      )}
      <div className="setup-footer">
        <span>25 questions · 10 XP per hint · 5 hints maximum</span>
        <button
          className="main-btn"
          type="button"
          disabled={starting || ["locked", "passed", "completed"].includes(level.status) || (level.status !== "in_progress" && level.available_questions < level.required_question_count)}
          onClick={startRun}
        >
          {starting ? "Opening..." : level.status === "in_progress" ? `Resume ${level.set_label}` : `Start ${level.set_label}`}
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
  const navigate = useNavigate();
  const [run, setRun] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [startingNext, setStartingNext] = useState(false);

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

  const result = run.result || {};
  const assessment = result.assessment || run.assessment;
  const sets = assessment?.sets || [];
  const setLabel = result.set_label || run.set_label || "Set";

  async function startSetTwo() {
    if (!result.next_set_level_id || startingNext) return;
    setStartingNext(true);
    setError("");
    try {
      const response = await levelsAPI.start(result.next_set_level_id, {});
      navigate(`/student/quiz/${result.next_set_level_id}?runId=${response.data.data.run_id}`);
    } catch (requestError) {
      setError(requestError.response?.data?.message || "Set 2 could not be started.");
      setStartingNext(false);
    }
  }

  return (
    <>
      <PageHeader
        eyebrow="UNIT ASSESSMENT RESULTS"
        title={assessment?.status === "passed" ? "Assessment passed" : assessment?.status === "failed" ? "Assessment not passed yet" : `${setLabel} complete`}
        description="Set scores and the combined assessment result are saved separately."
      />
      {error && <p className="auth-error" role="alert">{error}</p>}
      <section className="subject-syllabus-panel">
        {!assessment ? (
          <>
            <p>{run.quiz_label || "Legacy quiz"} · {run.status}</p>
            <p>Score: {Number(run.score_pct || 0).toFixed(1)}% · {run.correct_count}/{run.question_count} correct</p>
            <p>XP earned: {run.xp_earned || 0}</p>
          </>
        ) : (
          <>
            <h2>Set results</h2>
            <div className="assessment-set-results">
              {sets.map((set) => <article key={set.set_number}>
                <strong>{set.label}</strong>
                <span>{set.status === "not_started" ? "Not started" : `${set.correct_count || 0}/${set.question_count || 25} correct`}</span>
                <small>{set.status === "not_started" ? "25 questions" : `${Number(set.score_pct || 0).toFixed(1)}% · ${set.answered_count}/${set.question_count} answered`}</small>
              </article>)}
            </div>
            <p className="assessment-combined-score">Combined: {assessment.correct_count}/{assessment.question_count} correct · {Number(assessment.score_pct || 0).toFixed(1)}%</p>
            <p>Pass requirement: both sets must be completed, with at least {assessment.pass_required_correct} of {assessment.question_count} correct answers. A score of {assessment.pass_required_correct - 1} fails.</p>
            <p>Assessment status: {assessment.status.replaceAll("_", " ")}</p>
            <p>XP earned: {assessment.xp_earned || 0} · XP spent on hints: {assessment.hint_xp_spent || 0} · XP remaining: {assessment.xp_balance ?? 0}</p>
            <p>Tab switches in this set: {run.tab_switch_count ?? 0}</p>
            {assessment.status === "in_progress" && result.set_number === 1 && result.next_set_level_id && (
              <button className="main-btn" type="button" disabled={startingNext} onClick={startSetTwo}>
                {startingNext ? "Opening Set 2..." : "Start Set 2"}
              </button>
            )}
            {assessment.status === "passed" && <p>Combined score is at least {assessment.pass_required_correct}/{assessment.question_count}. The next unit is unlocked.</p>}
            {assessment.status === "failed" && <p>Combined score is below {assessment.pass_required_correct}/{assessment.question_count}. The next unit stays locked. Your failed assessment and question history are saved. A new assessment needs 50 eligible unseen questions.</p>}
          </>
        )}
        {result.unit_id && <button className="outline-btn" type="button" onClick={() => navigate(`/student/unit/${result.unit_id}`)}>Return to unit</button>}
        {result.subject_id && <button className="main-btn" type="button" onClick={() => navigate(`/student/subject/${result.subject_id}`)}>Return to learning map</button>}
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


export default App;
