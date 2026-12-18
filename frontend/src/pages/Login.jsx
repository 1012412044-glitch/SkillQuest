import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { authAPI } from "../services/api";

function Login() {
  const navigate = useNavigate();
  const [role, setRole] = useState("student");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleLogin(event) {
    event.preventDefault();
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
    <div className="auth-page">
      <div className="auth-brand-panel">
        <div className="sidebar-logo">
          <div className="logo-box">S</div>
          <span>SkillQuest</span>
        </div>

        <div className="auth-brand-content">
          <span className="eyebrow">BUILT FOR YOUR NEXT CHAPTER</span>

          <h1>
            Your preparation.
            <br />
            A purposeful path.
          </h1>

          <p>Learn. Play. Improve. Master.</p>

          <p className="auth-description">
            Turn your syllabus into focused technical quests. Build
            understanding, practice and confidence for your next interview.
          </p>

          <div className="chapter-card">
            <small>STARTING SUBJECTS</small>

            <h3>Build a learning path from your syllabus.</h3>

            <p>
              No progress or activity is shown until it has been recorded for
              your account.
            </p>
          </div>
        </div>
      </div>

      <div className="auth-form-panel">
        <form className="auth-form" onSubmit={handleLogin}>
          <button
            className="back-link"
            type="button"
            onClick={() => navigate("/login")}
          >
            Back to sign in
          </button>

          <h2>Welcome back.</h2>

          <p className="form-subtitle">
            Sign in to continue your placement preparation.
          </p>

          <div className="role-tabs">
            <button type="button" className={role === "student" ? "selected" : ""} onClick={() => setRole("student")}>Student</button>
            <button type="button" className={role === "teacher" ? "selected" : ""} onClick={() => setRole("teacher")}>Teacher</button>
          </div>

          <label>College email</label>
          <input type="email" autoComplete="email" required placeholder="your.email@college.edu" value={email} onChange={(event) => setEmail(event.target.value)} />

          <label>Password</label>
          <input type="password" autoComplete="current-password" required value={password} onChange={(event) => setPassword(event.target.value)} />

          <div className="remember">
            <span>Remember me</span>
            <button type="button" onClick={() => navigate("/account-recovery")}>Forgot password?</button>
          </div>

          {error && <p className="auth-error" role="alert">{error}</p>}

          <button className="primary-button" type="submit" disabled={loading}>
            {loading ? "Signing in..." : "Sign in"}
          </button>

          <div className="or-divider">or</div>

          <button className="google-button" type="button">G Continue with Google</button>

          <p className="create-account">
            New to SkillQuest?{" "}
            <button type="button" onClick={() => navigate("/register")}>
              Create an account
            </button>
          </p>
        </form>
      </div>
    </div>
  );
}

export default Login;
