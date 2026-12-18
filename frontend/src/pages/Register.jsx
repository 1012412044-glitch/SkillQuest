import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { authAPI } from "../services/api";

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

  async function handleRegister(event) {
    event.preventDefault();
    setError("");
    setSuccess("");

    if (password !== confirmPassword) {
      setError("The passwords do not match.");
      return;
    }

    setLoading(true);
    try {
      const response = await authAPI.register({
        name, email, password, confirm_password: confirmPassword, role,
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
            Your syllabus becomes a structured learning journey designed
            around what you need to practice next.
          </p>

          <div className="chapter-card">
            <small>YOUR LEARNING TRACK</small>
            <h3>From concepts to interview fluency.</h3>
            <p>Practice, assess, adapt, and improve.</p>
          </div>
        </div>
      </div>

      <div className="auth-form-panel">
        <form className="auth-form register-form" onSubmit={handleRegister}>
          <button
            className="back-link"
            type="button"
            onClick={() => navigate("/login")}
          >
            Back to sign in
          </button>

          <h2>Start your next chapter.</h2>

          <p className="form-subtitle">
            Create your account and build your interview path.
          </p>

          <div className="role-tabs">
            <button type="button" className={role === "student" ? "selected" : ""} aria-pressed={role === "student"} onClick={() => setRole("student")}>Student</button>
            <button type="button" className={role === "teacher" ? "selected" : ""} aria-pressed={role === "teacher"} onClick={() => setRole("teacher")}>Teacher</button>
          </div>

          <label>Full name</label>
          <input autoComplete="name" required placeholder="Your full name" value={name} onChange={(event) => setName(event.target.value)} />

          <label>College email</label>
          <input type="email" autoComplete="email" required placeholder="your.email@college.edu" value={email} onChange={(event) => setEmail(event.target.value)} />

          <div className="two-fields">
            <div>
              <label>Password</label>
              <input type="password" autoComplete="new-password" required value={password} onChange={(event) => setPassword(event.target.value)} />
            </div>

            <div>
              <label>Confirm password</label>
              <input type="password" autoComplete="new-password" required value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)} />
            </div>
          </div>

          <label>College</label>
          <input placeholder="Your college" />

          <div className="two-fields">
            <div>
              <label>Year of study</label>
              <select>
                <option>Third Year</option>
                <option>Second Year</option>
                <option>Final Year</option>
              </select>
            </div>

            <div>
              <label>Department</label>
              <select>
                <option>Computer Science</option>
                <option>Information Technology</option>
              </select>
            </div>
          </div>

          <label className="terms">
            <input type="checkbox" />
            I agree to the Terms of use and Privacy policy.
          </label>

          {error && <p className="auth-error" role="alert">{error}</p>}
          {success && <p className="auth-success" role="status">{success}</p>}

          <button className="primary-button" type="submit" disabled={loading}>
            {loading ? "Creating account..." : "Create account"}
          </button>

          <p className="create-account">
            Already have an account?{" "}
            <button type="button" onClick={() => navigate(`/login?role=${role}`)}>
              Sign in
            </button>
          </p>
        </form>
      </div>
    </div>
  );
}

export default Register;
