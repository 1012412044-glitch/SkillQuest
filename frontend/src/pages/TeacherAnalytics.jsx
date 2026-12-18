import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  CartesianGrid, Bar, BarChart, Cell, Pie, PieChart, ReferenceLine, ResponsiveContainer,
  Tooltip, XAxis, YAxis,
} from "recharts";
import { analyticsAPI } from "../services/api";

const percent = (v) => v == null ? "—" : `${Number(v).toFixed(1)}%`;
const tabs = ["All Students", "Needs Revision", "Passed", "Failed", "Unit-wise Classification", "Same Learning Difficulty", "Similar Learners (K-Means)"];
const tabLabels = {
  "All Students": "All students",
  "Needs Revision": "Needs support",
  Passed: "Furthest completed unit: passed",
  Failed: "Furthest completed unit: failed",
  "Unit-wise Classification": "Unit results",
  "Same Learning Difficulty": "Topic support",
  "Similar Learners (K-Means)": "Learning patterns",
};
const PAGE_SIZE = 10;

function MetricIcon({ kind }) {
  const shapes = {
    people: <><circle cx="9" cy="8" r="3"/><path d="M3 20v-1a6 6 0 0 1 12 0v1M16 5a3 3 0 0 1 0 6m2 3a5 5 0 0 1 3 5v1"/></>,
    passed: <><circle cx="12" cy="12" r="9"/><path d="m8 12 2.5 2.5L16.5 9"/></>,
    revision: <><path d="M12 3 2.8 19a1 1 0 0 0 .9 1.5h16.6a1 1 0 0 0 .9-1.5L12 3Z"/><path d="M12 9v4m0 3h.01"/></>,
    accuracy: <><path d="M4 19a9 9 0 1 1 16 0"/><path d="m12 14 4-5m-9 7h10"/></>,
  };
  return <span className={`teacher-metric-icon icon-${kind}`} aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">{shapes[kind] || shapes.accuracy}</svg></span>;
}
function Stat({ label, value, note, icon = "accuracy", onClick }) {
  const Tag = onClick ? "button" : "div";
  return <Tag className={`analytics-stat teacher-kpi ${onClick ? "is-clickable" : ""}`} type={onClick ? "button" : undefined} onClick={onClick}>
    <div className="teacher-kpi-top"><span>{label}</span><MetricIcon kind={icon}/></div><strong>{value ?? "—"}</strong><small>{note}</small>
  </Tag>;
}

export default function TeacherAnalytics() {
  const navigate = useNavigate();
  const [subjects, setSubjects] = useState([]), [subjectId, setSubjectId] = useState("");
  const [analytics, setAnalytics] = useState(null), [loading, setLoading] = useState(false), [error, setError] = useState("");
  const [activeTab, setActiveTab] = useState(tabs[0]), [unitFilter, setUnitFilter] = useState(""), [topicFilter, setTopicFilter] = useState(""), [clusterFilter, setClusterFilter] = useState(""), [unitResultFilter, setUnitResultFilter] = useState("");
  const [search, setSearch] = useState(""), [page, setPage] = useState(1), [classificationPage, setClassificationPage] = useState(1), [sort, setSort] = useState("name"), [reportId, setReportId] = useState(null);
  const [refreshVersion, setRefreshVersion] = useState(0), [directoryStatus, setDirectoryStatus] = useState("");
  useEffect(() => {
    analyticsAPI.teacherSubjects().then((r) => {
      const availableSubjects = r.data.data || [];
      setSubjects(availableSubjects);
      if (availableSubjects.length) setSubjectId((current) => current || String(availableSubjects[0].id));
    }).catch((e) => setError(e.response?.data?.message || "Unable to load subjects."));
  }, []);
  useEffect(() => {
    if (!subjectId) { setAnalytics(null); return; }
    let active = true; setLoading(true); setError("");
    analyticsAPI.teacher(subjectId).then((r) => { if (active) setAnalytics(r.data.data); })
      .catch((e) => { if (active) setError(e.response?.data?.message || "Unable to load analytics."); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [subjectId, refreshVersion]);
  const students = analytics?.students || [], performance = analytics?.performance || [], runs = analytics?.quiz_runs || [];
  const revisions = analytics?.needs_revision || [];
  const summary = analytics?.summary || {}, subject = subjects.find((s) => String(s.id) === subjectId);
  const latestOverallOutcomes = useMemo(
    () => new Map((analytics?.student_outcomes || []).map((outcome) => [outcome.student_id, outcome])),
    [analytics]
  );
  const assessmentGroups = useMemo(() => {
    const grouped = { passed: [], failed: [], in_progress: [], no_data: [] };
    students.forEach((s) => {
      const status = latestOverallOutcomes.get(s.student_id)?.status || "no_data";
      if (status === "passed" || status === "failed" || status === "in_progress") grouped[status].push(s.student_id);
      else grouped.no_data.push(s.student_id);
    });
    return grouped;
  }, [latestOverallOutcomes, students]);
  const performanceOverview = [
    { name: "Furthest completed unit passed", key: "passed", value: assessmentGroups.passed.length, color: "#6552c8" },
    { name: "Furthest completed unit failed", key: "failed", value: assessmentGroups.failed.length, color: "#d86466" },
    { name: "In progress", key: "in_progress", value: assessmentGroups.in_progress.length, color: "#c18b22" },
    { name: "No assessment yet", key: "no_data", value: assessmentGroups.no_data.length, color: "#cbc7d3" },
  ];
  const revisionStudentCount = new Set(revisions.map((r) => r.student_id)).size;
  const topics = useMemo(() => {
    const map = new Map();
    performance.forEach((r) => {
      const key = `${r.unit_no}:${r.topic_bank_id}`;
      const x = map.get(key) || { key, unit_no: r.unit_no, unit: r.unit, topic_bank_id: r.topic_bank_id, subtopic: r.subtopic, question_attempts: 0, correct_answers: 0, incorrect_answers: 0, students: new Set(), needs_revision: 0 };
      x.question_attempts += r.question_attempts; x.correct_answers += r.correct_answers; x.incorrect_answers += r.incorrect_answers;
      x.students.add(r.student_id); x.needs_revision += Number(r.needs_revision); map.set(key, x);
    });
    return [...map.values()].map((r) => ({ ...r, student_count: r.students.size, accuracy_pct: r.question_attempts ? r.correct_answers * 100 / r.question_attempts : 0 }));
  }, [performance]);
  const unitChart = analytics?.unit_outcomes || [];
  const filteredStudents = useMemo(() => {
    let rows = [...students];
    if (directoryStatus) {
      const ids = new Set(directoryStatus === "revision" ? revisions.map((r) => r.student_id) : directoryStatus === "failed_attempt" ? students.filter((student) => Number(student.failed_quiz_attempts) > 0).map((student) => student.student_id) : assessmentGroups[directoryStatus] || []); rows = rows.filter((r) => ids.has(r.student_id));
    } else if (activeTab === "Needs Revision" || activeTab === "Same Learning Difficulty") {
      const ids = new Set(revisions.filter((r) => (!unitFilter || String(r.unit_no) === unitFilter) && (!topicFilter || String(r.topic_bank_id) === topicFilter)).map((r) => r.student_id)); rows = rows.filter((r) => ids.has(r.student_id));
    } else if (activeTab === "Passed" || activeTab === "Failed") {
      const status = activeTab === "Passed" ? "passed" : "failed";
      rows = rows.filter((r) => (unitFilter
        ? r.unit_outcomes?.[unitFilter]?.status
        : latestOverallOutcomes.get(r.student_id)?.status) === status);
    } else if (activeTab === "Unit-wise Classification" && unitFilter) {
      let ids;
      if (["passed", "failed", "in_progress"].includes(unitResultFilter)) ids = new Set(students.filter((s) => s.unit_outcomes?.[unitFilter]?.status === unitResultFilter).map((s) => s.student_id));
      else if (unitResultFilter === "not_attempted") ids = new Set(students.filter((s) => !s.unit_outcomes?.[unitFilter] || s.unit_outcomes[unitFilter].status === "no_data").map((s) => s.student_id));
      else if (unitResultFilter === "needs_revision") ids = new Set(revisions.filter((r) => String(r.unit_no) === unitFilter && (!topicFilter || String(r.topic_bank_id) === topicFilter)).map((r) => r.student_id));
      else ids = new Set(topicFilter
          ? performance.filter((r) => String(r.unit_no) === unitFilter && String(r.topic_bank_id) === topicFilter).map((r) => r.student_id)
          : students.filter((s) => s.unit_outcomes?.[unitFilter]?.status !== "no_data").map((s) => s.student_id));
      rows = rows.filter((r) => ids.has(r.student_id));
    } else if (activeTab === "Similar Learners (K-Means)") {
      const ids = new Set(performance.filter((r) => r.performance_cluster?.status === "available" && (!clusterFilter || r.performance_cluster.label === clusterFilter)).map((r) => r.student_id)); rows = rows.filter((r) => ids.has(r.student_id));
    } else if (activeTab === "All Students" && (unitFilter || topicFilter)) {
      const ids = new Set(performance.filter((r) => (!unitFilter || String(r.unit_no) === unitFilter) && (!topicFilter || String(r.topic_bank_id) === topicFilter)).map((r) => r.student_id)); rows = rows.filter((r) => ids.has(r.student_id));
    }
    if (search.trim()) rows = rows.filter((r) => `${r.student_name} ${r.student_email || ""}`.toLowerCase().includes(search.trim().toLowerCase()));
    return rows.sort((a, b) => sort === "accuracy" ? (b.accuracy_pct ?? -1) - (a.accuracy_pct ?? -1) : sort === "revision" ? b.needs_revision_count - a.needs_revision_count : a.student_name.localeCompare(b.student_name));
  }, [students, revisions, runs, performance, activeTab, unitFilter, topicFilter, clusterFilter, unitResultFilter, search, sort, directoryStatus, assessmentGroups, latestOverallOutcomes]);
  const selected = students.find((s) => s.student_id === reportId);
  const selectedUnitOutcomes = Object.values(selected?.unit_outcomes || {}).sort((a, b) => a.unit_no - b.unit_no);
  const reportRows = performance.filter((r) => r.student_id === reportId), reportRuns = runs.filter((r) => r.student_id === reportId);
  const reportUnits = useMemo(() => {
    const map = new Map();
    reportRows.forEach((r) => { const item = map.get(r.unit_no) || { unit_no: r.unit_no, unit: r.unit, attempts: 0, correct: 0, wrong: 0, timeouts: 0 }; item.attempts += r.question_attempts; item.correct += r.correct_answers; item.wrong += r.incorrect_answers; item.timeouts += r.timeouts; map.set(r.unit_no, item); });
    return [...map.values()].sort((a, b) => a.unit_no - b.unit_no).map((r) => ({ ...r, accuracy: r.attempts ? r.correct * 100 / r.attempts : 0 }));
  }, [reportRows]);
  const pageCount = Math.max(1, Math.ceil(filteredStudents.length / PAGE_SIZE));
  const pageRows = filteredStudents.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);
  const classificationPageCount = Math.max(1, Math.ceil(filteredStudents.length / PAGE_SIZE));
  const classificationRows = filteredStudents.slice((classificationPage - 1) * PAGE_SIZE, classificationPage * PAGE_SIZE);
  useEffect(() => { setPage(1); setClassificationPage(1); }, [filteredStudents]);
  function logout() { localStorage.removeItem("skillquest_token"); localStorage.removeItem("skillquest_role"); navigate("/login", { replace: true }); }
  function chooseTab(tab) { setActiveTab(tab); setPage(1); setUnitFilter(""); setTopicFilter(""); setClusterFilter(""); setUnitResultFilter(""); setDirectoryStatus(""); }
  const openTopic = (row) => { setDirectoryStatus(""); setActiveTab("Same Learning Difficulty"); setUnitFilter(String(row.unit_no)); setTopicFilter(String(row.topic_bank_id)); setPage(1); };
  function showDirectory(filter = "") { const normalized = filter === "Needs Revision" ? "revision" : filter; setReportId(null); setDirectoryStatus(normalized); setUnitFilter(""); setTopicFilter(""); setClusterFilter(""); setUnitResultFilter(""); setActiveTab(filter === "passed" ? "Passed" : filter === "failed" ? "Failed" : filter === "Needs Revision" ? "Needs Revision" : tabs[0]); setPage(1); requestAnimationFrame(() => document.getElementById("student-directory")?.scrollIntoView({ behavior: "smooth", block: "start" })); }
  const teachingPriorities = useMemo(() => {
    const priorities = [];
    const revisionByTopic = new Map();
    revisions.forEach((r) => { const k = `${r.unit_no}:${r.topic_bank_id}`; const item = revisionByTopic.get(k) || { unit_no: r.unit_no, topic_bank_id: r.topic_bank_id, topic: r.subtopic, students: new Set() }; item.students.add(r.student_id); revisionByTopic.set(k, item); });
    [...revisionByTopic.values()].sort((a, b) => b.students.size - a.students.size).slice(0, 2).forEach((r) => priorities.push({ title: `${r.students.size} ${r.students.size === 1 ? "student needs" : "students need"} support in ${r.topic}`, detail: `Unit ${r.unit_no} · revision rule met`, action: "View students", onClick: () => openTopic(r) }));
    const lowUnit = [...unitChart].filter((u) => !u.noData && u.failed > 0).sort((a, b) => b.failed - a.failed)[0];
    if (lowUnit && priorities.length < 3) priorities.push({ title: `Unit ${lowUnit.unit_no} has ${lowUnit.failed} failed assessment${lowUnit.failed === 1 ? "" : "s"}`, detail: `${lowUnit.passed + lowUnit.failed} students with completed results in saved data`, action: "View unit", onClick: () => { setDirectoryStatus(""); setTopicFilter(""); setClusterFilter(""); setActiveTab("Unit-wise Classification"); setUnitFilter(String(lowUnit.unit_no)); document.getElementById("student-classification")?.scrollIntoView({ behavior: "smooth" }); } });
    const noDataCount = assessmentGroups.no_data.length;
    if (noDataCount && priorities.length < 3) priorities.push({ title: `${noDataCount} ${noDataCount === 1 ? "student has" : "students have"} no assessment data`, detail: "No saved quiz result is available for this subject.", action: "View students", onClick: () => showDirectory("no_data") });
    return priorities.slice(0, 3);
  }, [revisions, unitChart, assessmentGroups, showDirectory]);
  const greeting = new Date().getHours() < 12 ? "Good morning" : new Date().getHours() < 18 ? "Good afternoon" : "Good evening";
  return <div className="teacher-page subject-analytics-page"><aside className="teacher-sidebar"><Link to="/teacher" className="teacher-sidebar-brand"><span className="logo-mark">S</span><span>SkillQuest</span></Link><span className="teacher-sidebar-label">TEACHING</span><nav aria-label="Teacher dashboard"><a href="#teacher-overview">Class overview</a><a href="#teacher-performance">Performance</a><a href="#topic-accuracy">Topic accuracy</a><a href="#student-classification">Student filters</a><a href="#student-directory">Student directory</a></nav><span className="teacher-sidebar-note">GUIDE · SUPPORT · GROW</span></aside><div className="teacher-shell-main"><header className="teacher-top"><Link to="/teacher" className="logo"><span className="logo-mark">S</span><span>SkillQuest</span></Link><div><span>Teacher workspace</span><strong>Subject performance</strong></div><button className="logout-button" type="button" onClick={logout}>Sign out</button></header>
    <main className="teacher-content"><section className="teacher-hero"><div><span className="teacher-hero-eyebrow">{greeting}, Teacher</span><h1>{reportId ? `${selected?.student_name || "Student"}’s Report` : "Classroom Analytics"}</h1><p>{reportId ? `Individual performance and learning history for ${subject?.name || "this subject"}.` : "Understand student performance, identify learning gaps, and plan better teaching interventions."}</p></div><div className="teacher-hero-actions"><label htmlFor="teacher-analytics-subject">SUBJECT<select id="teacher-analytics-subject" value={subjectId} onChange={(e) => { setSubjectId(e.target.value); setReportId(null); setDirectoryStatus(""); }}><option value="">Select a subject</option>{subjects.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label><button type="button" className="teacher-refresh-button" disabled={!subjectId || loading} onClick={() => setRefreshVersion((v) => v + 1)}><span aria-hidden="true">↻</span> Refresh</button></div></section>
      {error && <p className="auth-error" role="alert">{error}</p>}{loading && <div className="auth-checking" role="status">Loading analytics…</div>}
      {!loading && analytics && !reportId && <>
        <div className="analytics-subject-context"><strong>{subject?.name}</strong><span>{analytics.processed_syllabus_count} processed syllabi · {summary.student_count || 0} students</span></div>
        <div className="teacher-stats"><Stat icon="people" label="TOTAL STUDENTS" value={summary.student_count || 0} note="Students with a processed syllabus" onClick={() => showDirectory()}/><Stat icon="passed" label="FURTHEST UNIT PASS" value={assessmentGroups.passed.length} note="Students whose furthest completed unit passed" onClick={() => showDirectory("passed")}/><Stat icon="revision" label="FAILED ATTEMPTS" value={summary.failed_quiz_attempts || 0} note={`${summary.students_with_failed_attempts || 0} students · all saved failed attempts`} onClick={() => showDirectory("failed_attempt")}/><Stat icon="revision" label="STUDENTS NEEDING SUPPORT" value={revisionStudentCount} note="At least 5 topic answers, below 60% accuracy" onClick={() => showDirectory("Needs Revision")}/><Stat icon="accuracy" label="CLASS ACCURACY" value={percent(summary.accuracy_pct)} note={`${summary.correct_answers || 0} correct of ${summary.question_attempts || 0} graded answers`}/></div>
        <section className="white-card teacher-performance-overview" id="teacher-overview"><div className="card-heading"><div><span>CLASS OUTCOMES</span><p>Each student is counted once at the furthest unit with a completed result. An unfinished result does not replace a pass or fail.</p></div><span className="teacher-data-pill">{summary.student_count || 0} students</span></div><div className="teacher-overview-layout"><div className="teacher-donut-wrap"><ResponsiveContainer width="100%" height={260}><PieChart><Pie data={performanceOverview} dataKey="value" nameKey="name" cx="50%" cy="50%" innerRadius={76} outerRadius={105} paddingAngle={3} stroke="none" onClick={(entry) => showDirectory(entry.key)}>{performanceOverview.map((entry) => <Cell key={entry.key} fill={entry.color} style={{ cursor: "pointer" }}/>)}</Pie><Tooltip formatter={(v, name, payload) => [`${v} students · ${summary.student_count ? (v * 100 / summary.student_count).toFixed(1) : 0}%`, name]}/></PieChart></ResponsiveContainer><div className="teacher-donut-center"><strong>{summary.student_count || 0}</strong><span>students</span></div></div><div className="teacher-performance-legend">{performanceOverview.map((item) => <button type="button" key={item.key} onClick={() => showDirectory(item.key)}><span className="legend-dot" style={{ "--legend-color": item.color }}/><span>{item.name}</span><strong>{item.value}</strong></button>)}</div></div></section>
        <div className="teacher-visual-grid" id="teacher-performance">
          
          <section className="white-card teacher-visual"><div className="card-heading"><div><span>UNIT ASSESSMENT RESULTS</span><p>Each student is counted once by their latest completed result in that unit. In-progress appears only when no completed result exists. Select a segment to view students.</p></div></div><div className="teacher-unit-legend"><span><i className="unit-key unit-passed"/>Passed students</span><span><i className="unit-key unit-failed"/>Failed students</span><span><i className="unit-key unit-not-attempted"/>Not attempted</span><span><i className="unit-key unit-in-progress"/>In progress</span></div><ResponsiveContainer width="100%" height={300}><BarChart data={unitChart} layout="vertical" margin={{ left: 8, right: 10 }} onClick={(e) => { const active = e?.activePayload?.[0]; if (active?.payload) { setDirectoryStatus(""); setActiveTab("Unit-wise Classification"); setUnitFilter(String(active.payload.unit_no)); setUnitResultFilter(["passed", "failed", "not_attempted", "in_progress"].includes(active.dataKey) ? active.dataKey : ""); setPage(1); } }}><CartesianGrid strokeDasharray="3 3"/><XAxis type="number"/><YAxis type="category" dataKey="name" width={62}/><Tooltip/><Bar dataKey="passed" stackId="a" name="Passed students" fill="#6552c8"/><Bar dataKey="failed" stackId="a" name="Failed students" fill="#d86466"/><Bar dataKey="not_attempted" stackId="a" name="Not attempted" fill="#b8b3c2"/><Bar dataKey="in_progress" stackId="a" name="In progress" fill="#c18b22"/></BarChart></ResponsiveContainer><div className="teacher-no-data-list">{unitChart.filter((u) => u.noData).map((u) => <span key={u.unit_no}>{u.name}: No Quiz Data</span>)}{unitChart.filter((u) => !u.noData).map((u) => { const total = u.passed + u.failed; return <span key={u.unit_no}>{u.name}: {total ? `${(u.passed * 100 / total).toFixed(1)}% passed · ${(u.failed * 100 / total).toFixed(1)}% failed` : "No completed assessments"}</span>; })}</div></section>
          
          <section className="white-card teacher-visual teacher-topic-chart" id="topic-accuracy">
            <div className="card-heading"><div><span>TOPIC ACCURACY</span><p>Class accuracy by topic. Hover a bar to see its full name and accuracy.</p></div><span className="teacher-chart-tag">60% SUPPORT TARGET</span></div>
            <div className="teacher-topic-legend"><span><i className="topic-key topic-key-strong"/>60% or higher with 5+ answers</span><span><i className="topic-key topic-key-low"/>Below 60% with 5+ answers</span><span><i className="topic-key topic-key-limited"/>Fewer than 5 answers</span><span><i className="topic-key topic-key-target"/>Dashed line: 60% target</span></div>
            <ResponsiveContainer width="100%" height={320}>
              <BarChart data={topics} margin={{ top: 12, right: 10, bottom: 4, left: 0 }} onClick={(e) => { const row = e?.activePayload?.[0]?.payload; if (row) openTopic(row); }}>
                <CartesianGrid strokeDasharray="3 3"/>
                <XAxis dataKey="key" tick={false} tickLine={false}/>
                <YAxis type="number" domain={[0, 100]} unit="%" width={38}/>
                <Tooltip cursor={{ fill: "#f3f0fb" }} content={({ active, payload }) => { if (!active || !payload?.length) return null; const row = payload[0].payload; return <div className="teacher-chart-tooltip"><strong>{row.subtopic}</strong><div>Accuracy: {Number(row.accuracy_pct).toFixed(1)}%</div><div>{row.question_attempts} graded answers; {row.correct_answers} correct / {row.incorrect_answers} incorrect</div><div>{row.question_attempts < 5 ? "Fewer than 5 graded answers" : row.accuracy_pct < 60 ? "Below 60% support target" : "At least 60% support target"}</div></div>; }}/>
                <ReferenceLine y={60} stroke="#e58c32" strokeDasharray="5 4"/>
                <Bar dataKey="accuracy_pct" name="Accuracy" radius={[5, 5, 0, 0]}>{topics.map((r) => <Cell key={r.key} fill={r.question_attempts < 5 ? "#b8b3c2" : r.accuracy_pct >= 60 ? "#6552c8" : "#d86466"}/>)}</Bar>
              </BarChart>
            </ResponsiveContainer>
            <p className="teacher-chart-caption">Hover a bar for the full topic name and accuracy. Click a topic to view students meeting the support rule.</p>
          </section>
        </div>
        
        <section className="teacher-priorities"><div className="teacher-priority-heading"><div><span>TEACHING PRIORITIES</span><h2>Where to focus next</h2></div><small>Based on this subject’s saved results</small></div>{teachingPriorities.length ? <div className="teacher-priority-grid">{teachingPriorities.map((item, i) => <article key={`${item.title}-${i}`}><span className="teacher-priority-index">0{i + 1}</span><div><strong>{item.title}</strong><p>{item.detail}</p></div><button type="button" onClick={item.onClick}>{item.action}<span aria-hidden="true">→</span></button></article>)}</div> : <div className="teacher-priority-empty">No immediate teaching priorities can be identified from the saved results yet.</div>}</section>
        <section className="white-card teacher-classifications" id="student-classification"><div className="card-heading"><div><span>STUDENT CLASSIFICATION</span><p>Find a group, then open a report for an individual student.</p></div><button type="button" className="teacher-reset-button" onClick={() => { chooseTab(tabs[0]); setSearch(""); }}>Reset filters</button></div><div className="teacher-segmented" role="tablist">{tabs.map((tab) => { const count = tab === "All Students" ? students.length : tab === "Needs Revision" || tab === "Same Learning Difficulty" ? revisionStudentCount : tab === "Passed" ? assessmentGroups.passed.length : tab === "Failed" ? assessmentGroups.failed.length : tab === "Similar Learners (K-Means)" ? new Set(performance.filter((r) => r.performance_cluster?.status === "available").map((r) => r.student_id)).size : null; return <button type="button" role="tab" aria-selected={activeTab === tab} className={activeTab === tab ? "active" : ""} key={tab} onClick={() => chooseTab(tab)}>{tabLabels[tab]}{count != null && <span className="teacher-tab-count">{count}</span>}</button>; })}</div>
          <div className="teacher-filter-row"><label>Unit <select value={unitFilter} onChange={(e) => { setDirectoryStatus(""); setUnitFilter(e.target.value); setTopicFilter(""); setPage(1); }}><option value="">All units</option>{Array.from({ length: 6 }, (_, i) => <option value={String(i + 1)} key={i}>Unit {i + 1}</option>)}</select></label><label>Topic <select value={topicFilter} onChange={(e) => { setDirectoryStatus(""); setTopicFilter(e.target.value); setPage(1); }}><option value="">All topics</option>{topics.filter((r) => !unitFilter || String(r.unit_no) === unitFilter).map((r) => <option key={r.key} value={String(r.topic_bank_id)}>{r.subtopic}</option>)}</select></label>{activeTab === "Unit-wise Classification" && unitFilter && <label>Unit result <select value={unitResultFilter} onChange={(e) => { setUnitResultFilter(e.target.value); setPage(1); }}><option value="">All students with unit activity</option><option value="passed">Passed</option><option value="failed">Failed</option><option value="needs_revision">Needs support</option><option value="not_attempted">Not attempted</option><option value="in_progress">In progress</option></select></label>}{activeTab === "Similar Learners (K-Means)" && <label>Learning pattern <select value={clusterFilter} onChange={(e) => { setClusterFilter(e.target.value); setPage(1); }}><option value="">All patterns</option>{[...new Set(performance.map((r) => r.performance_cluster?.label).filter(Boolean))].map((name) => <option key={name}>{name}</option>)}</select></label>}</div>
          <div className="card-heading"><div><span>{filteredStudents.length} matching students</span><p className="teacher-table-note">Attempt totals include saved passes, failures, and unfinished runs. Outcome filters use the latest completed result.</p></div></div><div className="teacher-table-scroll"><table className="teacher-classification-table"><thead><tr><th>Student</th><th>Accuracy</th><th>Total attempts</th><th>Passed / failed / unfinished</th><th>Topics needing support</th><th>Report</th></tr></thead><tbody>{filteredStudents.length === 0 ? <tr><td colSpan="6">No students match this classification.</td></tr> : classificationRows.map((s) => { const unfinished = Math.max(0, (s.quiz_attempts || 0) - (s.passed_quiz_attempts || 0) - (s.failed_quiz_attempts || 0)); return <tr key={s.student_id}><td>{s.student_name}</td><td>{percent(s.accuracy_pct)}</td><td>{s.quiz_attempts}</td><td>{s.passed_quiz_attempts} / {s.failed_quiz_attempts} / {unfinished}</td><td>{s.needs_revision_count}</td><td><button className="analytics-link-button" onClick={() => setReportId(s.student_id)}>View report</button></td></tr>; })}</tbody></table></div><div className="teacher-pagination"><button type="button" disabled={classificationPage <= 1} onClick={() => setClassificationPage(classificationPage - 1)}>Previous</button><span>Showing {classificationRows.length} of {filteredStudents.length} students · Page {classificationPage} of {classificationPageCount}</span><button type="button" disabled={classificationPage >= classificationPageCount} onClick={() => setClassificationPage(classificationPage + 1)}>Next</button></div></section>
        <section className="white-card teacher-directory" id="student-directory"><div className="card-heading"><div><span>STUDENT DIRECTORY</span><p>{filteredStudents.length} students in this view · showing {PAGE_SIZE} per page</p></div><span className="teacher-data-pill">{pageRows.length} shown</span></div><div className="teacher-filter-row"><label>Search by name or email <input value={search} onChange={(e) => { setSearch(e.target.value); setPage(1); }} placeholder="Name or email"/></label><label>Sort by <select value={sort} onChange={(e) => setSort(e.target.value)}><option value="name">Name</option><option value="accuracy">Accuracy</option><option value="revision">Support topics</option></select></label></div><div className="teacher-table-scroll"><table className="teacher-directory-table"><thead><tr><th>Student</th><th>Accuracy</th><th>Completed attempts</th><th>Passed attempts</th><th>Failed attempts</th><th>Topics needing support</th><th>Report</th></tr></thead><tbody>{pageRows.length ? pageRows.map((s) => { const status = s.latest_outcome?.status || "no_data"; const unitLabel = s.latest_outcome?.unit_no ? `Unit ${s.latest_outcome.unit_no}: ` : ""; const statusLabel = status === "passed" ? `${unitLabel}Passed` : status === "failed" ? `${unitLabel}Failed` : status === "in_progress" ? `${unitLabel}In progress` : "No assessment"; return <tr key={s.student_id}><td><strong>{s.student_name}</strong><small className="teacher-student-email">{s.student_email || ""}</small><span className={`teacher-status-badge ${status === "passed" ? "status-passed" : status === "failed" ? "status-failed" : status === "in_progress" ? "status-progress" : "status-neutral"}`}>{statusLabel}</span></td><td><strong className="teacher-table-accuracy">{percent(s.accuracy_pct)}</strong></td><td>{(s.passed_quiz_attempts || 0) + (s.failed_quiz_attempts || 0)}</td><td><span className="teacher-status-badge status-passed">{s.passed_quiz_attempts}</span></td><td><span className="teacher-status-badge status-failed">{s.failed_quiz_attempts}</span></td><td><span className={s.needs_revision_count ? "teacher-revision-badge" : "teacher-status-badge status-neutral"}>{s.needs_revision_count} topics</span></td><td><button className="teacher-report-button" onClick={() => { setDirectoryStatus(""); setReportId(s.student_id); }}>View Report <span aria-hidden="true">→</span></button></td></tr>; }) : <tr><td colSpan="7" className="teacher-empty-cell">No students match these filters. Try clearing filters or choosing another category.</td></tr>}</tbody></table></div><div className="teacher-pagination"><button disabled={page <= 1} onClick={() => setPage(page - 1)}>← Previous</button><span>Page {page} of {pageCount}</span><button disabled={page >= pageCount} onClick={() => setPage(page + 1)}>Next →</button></div></section>
        <section className="white-card teacher-kmeans"><div className="card-heading"><span>LEARNING PATTERNS</span><p>Optional descriptive grouping based on saved performance features. It does not determine official outcomes.</p></div><p>{analytics.ml?.performance_clusters?.status === "ready" ? `${analytics.ml.performance_clusters.cluster_count} neutral groups across ${analytics.ml.performance_clusters.eligible_group_count} eligible student histories. Features are scaled before clustering.` : analytics.ml?.performance_clusters?.message || "Insufficient saved data to form groups."}</p>{analytics.ml?.performance_clusters?.status === "ready" && <div className="teacher-cluster-grid">{[...new Map(performance.filter((r) => r.performance_cluster?.status === "available").map((r) => [r.performance_cluster.label, r.performance_cluster.explanation])).entries()].map(([name, explanation]) => <article key={name}><strong>{name}</strong><p>{explanation}</p><small>{new Set(performance.filter((r) => r.performance_cluster?.label === name).map((r) => r.student_id)).size} students represented</small></article>)}</div>}</section>
      </>}
      {!loading && reportId && selected && <>
        <div className="analytics-drilldown-nav"><button className="outline-btn" onClick={() => { setReportId(null); setDirectoryStatus(""); }}>← Back to class analytics</button></div>
        <section className="teacher-student-profile"><div className="teacher-profile-avatar">{selected.student_name.split(/\s+/).map((part) => part[0]).slice(0, 2).join("").toUpperCase()}</div><div><span>INDIVIDUAL STUDENT REPORT</span><h2>{selected.student_name}</h2><p>{selected.student_email || ""} · {subject?.name || "Selected subject"}</p></div><span className={`teacher-profile-tag ${selected.latest_outcome?.status === "failed" ? "status-failed" : selected.latest_outcome?.status === "passed" ? "status-passed" : selected.latest_outcome?.status === "in_progress" ? "status-progress" : "status-neutral"}`}>{selected.latest_outcome?.status === "no_data" ? "No assessment" : `${selected.latest_outcome?.status === "in_progress" ? "In progress" : `Latest: ${selected.latest_outcome?.status}`} · Unit ${selected.latest_outcome?.unit_no}`}</span></section>
        <section className="white-card teacher-latest-outcomes"><div className="card-heading"><div><span>LATEST RESULT BY UNIT</span><p>Each unit uses its latest completed result. An unfinished run appears only when that unit has no completed result.</p></div></div><div className="teacher-latest-outcome-grid">{selectedUnitOutcomes.map((outcome) => <article key={outcome.unit_no}><span>UNIT {outcome.unit_no}</span><strong className={`teacher-outcome-status status-${outcome.status}`}>{outcome.status === "no_data" ? "Not attempted" : outcome.status === "in_progress" ? "In progress" : outcome.status[0].toUpperCase() + outcome.status.slice(1)}</strong><small>{outcome.unit}</small></article>)}</div></section>
        <div className="teacher-stats teacher-report-kpis"><Stat icon="accuracy" label="OVERALL ACCURACY" value={percent(selected.accuracy_pct)} note="Across saved graded answers"/><Stat icon="people" label="GRADED QUESTIONS" value={selected.question_attempts} note={`${selected.correct_answers} correct · ${selected.incorrect_answers} incorrect · ${selected.timeouts} timeouts`}/><Stat icon="passed" label="UNITS ATTEMPTED" value={reportUnits.length} note="Units with saved question activity"/><Stat icon="revision" label="TOPICS NEEDING SUPPORT" value={selected.needs_revision_count} note="Topics meeting the rule"/><Stat icon="accuracy" label="HINTS USED" value={selected.hint_usage_count} note="Recorded hint views"/><Stat icon="accuracy" label="TAB SWITCHES" value={selected.tab_switch_count} note="Only where recorded"/></div>
        <section className="white-card teacher-report-progress"><div className="card-heading"><div><span>UNIT-WISE PROGRESS</span><p>Accuracy and answer counts from the student's saved topic attempts.</p></div></div>{reportUnits.length ? <div className="teacher-unit-progress-list">{reportUnits.map((u) => <article key={u.unit_no}><div className="teacher-unit-progress-heading"><strong>Unit {u.unit_no} · {u.unit}</strong><span>{percent(u.accuracy)} accuracy</span></div><div className="teacher-progress-track"><span style={{ width: `${Math.max(0, Math.min(100, u.accuracy))}%` }}/></div><small>{u.attempts} graded · {u.correct} correct · {u.wrong} incorrect · {u.timeouts} timeouts</small></article>)}</div> : <p className="teacher-empty-note">No unit question activity is saved for this student.</p>}</section>
        <section className="white-card teacher-table"><div className="card-heading"><div><span>UNIT ASSESSMENT RESULTS</span><p>Saved Quiz A and Quiz B results.</p></div></div><div className="teacher-table-scroll"><table><thead><tr><th>Unit</th><th>Quiz</th><th>Set results</th><th>Status</th><th>Correct / answered</th><th>Score</th></tr></thead><tbody>{reportRuns.length ? reportRuns.map((r, i) => <tr key={r.assessment_id || r.run_id || i}><td>{r.unit_no}. {r.unit}</td><td>{r.quiz_label}</td><td>{(r.sets || []).map((set) => `${set.label}: ${set.status === "not_started" ? "not started" : `${set.correct_count || 0}/${set.question_count || 25}`}`).join(" · ") || "Historical single-set run"}</td><td><span className={`teacher-status-badge ${r.status === "passed" ? "status-passed" : r.status === "failed" ? "status-failed" : "status-progress"}`}>{r.status}</span></td><td>{r.correct_count}/{r.answered_count}</td><td>{percent(r.score_pct)}</td></tr>) : <tr><td colSpan="6">No saved assessments.</td></tr>}</tbody></table></div></section>
        <section className="white-card teacher-table"><div className="card-heading"><div><span>TOPIC PERFORMANCE AND LEARNING SUPPORT</span><p>Recorded answer results and saved question guidance.</p></div></div><div className="teacher-table-scroll"><table><thead><tr><th>Unit / topic</th><th>Correct / incorrect / timeout</th><th>Accuracy</th><th>Average response</th><th>Hints / tab switches</th><th>Saved hints and explanations</th></tr></thead><tbody>{reportRows.length ? reportRows.map((r) => <tr key={`${r.unit_id}-${r.topic_bank_id}`}><td>{r.unit_no}. {r.unit}<small>{r.subtopic}{r.needs_revision ? " · Needs Revision" : ""}</small></td><td>{r.correct_answers} / {r.incorrect_answers} / {r.timeouts}<small>{r.question_attempts} graded answers</small></td><td><div className="teacher-topic-accuracy"><span>{r.question_attempts < 5 ? "Limited evidence" : percent(r.accuracy_pct)}</span><div className="teacher-progress-track"><span style={{ width: `${r.question_attempts < 5 ? 0 : Math.max(0, Math.min(100, r.accuracy_pct || 0))}%` }}/></div></div></td><td>{r.average_response_time_sec == null ? "Not recorded" : `${r.average_response_time_sec}s`}</td><td>{r.hint_usage_count} / {r.tab_switch_count}</td><td>{r.saved_learning_support?.length ? r.saved_learning_support.map((text, i) => <small className="teacher-guidance-text" key={i}>{text}</small>) : <span className="teacher-muted">No saved explanation for missed questions</span>}</td></tr>) : <tr><td colSpan="6">No topic attempts saved.</td></tr>}</tbody></table></div></section>
      </>}
    </main></div></div>;
}
