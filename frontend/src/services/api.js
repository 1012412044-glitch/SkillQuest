import axios from "axios";

const api = axios.create({
  baseURL:
    import.meta.env.VITE_API_URL ||
    "http://127.0.0.1:5000/api",

  timeout: 180000
});


/* ================================
   JWT TOKEN
================================ */

api.interceptors.request.use((config) => {
  const token = localStorage.getItem(
    "skillquest_token"
  );

  if (token) {
    config.headers.Authorization =
      `Bearer ${token}`;
  }

  return config;
});


/* ================================
   AUTH
================================ */

export const authAPI = {

  login: (data) =>
    api.post("/auth/login", data),

  register: (data) =>
    api.post("/auth/register", data),

  me: () =>
    api.get("/auth/me")
};


/* ================================
   SUBJECTS
================================ */

export const subjectsAPI = {

  getAll: () =>
    api.get("/subjects"),

  get: (subjectId) =>
    api.get(`/subjects/${subjectId}`),

  getUnits: (subjectId) =>
    api.get(`/subjects/${subjectId}/units`)
};


/* ================================
   SYLLABUS
================================ */

export const syllabusAPI = {

  upload: (subjectId, formData, onUploadProgress) =>
    api.post(
      `/subjects/${subjectId}/syllabus`,
      formData,
      {
        onUploadProgress
      }
    ),

  list: (params) =>
    api.get("/syllabi", { params }),

  get: (syllabusId) =>
    api.get(`/syllabi/${syllabusId}`),

  units: (syllabusId) =>
    api.get(`/syllabi/${syllabusId}/units`),

  extract: (syllabusId) =>
    api.post(`/syllabi/${syllabusId}/extract`),

  analyze: (syllabusId) =>
    api.post(`/syllabi/${syllabusId}/analyze`),

  delete: (syllabusId) =>
    api.delete(`/syllabi/${syllabusId}`)
};


/* ================================
   QUESTION BANK STATUS
================================ */

export const topicBanksAPI = {
  get: (topicBankId) =>
    api.get(`/topic-banks/${topicBankId}`),

  generate: (topicBankId) =>
    api.post(`/topic-banks/${topicBankId}/generate`)
};


/* ================================
   LEVELS
================================ */

export const levelsAPI = {

  get: (levelId) =>
    api.get(`/levels/${levelId}`),

  getUnitLevels: (unitId) =>
    api.get(`/units/${unitId}/levels`),

  getSubjectLevels: (subjectId) =>
    api.get(
      `/subjects/${subjectId}/levels`
    ),

  start: (levelId, data) =>
    api.post(
      `/levels/${levelId}/runs`,
      data
    )
};


export const runsAPI = {
  get: (runId) => api.get(`/runs/${runId}`),
  next: (runId) => api.get(`/runs/${runId}/next`),
  abandon: (runId) => api.post(`/runs/${runId}/abandon`),
  hint: (attemptId) => api.get(`/attempts/${attemptId}/hint`),
  recordTabSwitch: (attemptId) => api.post(`/attempts/${attemptId}/events`, { event: "tab_switch" }),
  submit: (attemptId, answer) => api.post(`/attempts/${attemptId}/submit`, { answer }),
  timeout: (attemptId) => api.post(`/attempts/${attemptId}/timeout`)
};


/* ================================
   QUESTIONS
================================ */

export const questionsAPI = {

  getQuestions: (
    levelId,
    params
  ) =>
    api.get(
      `/levels/${levelId}/questions`,
      {
        params
      }
    ),

  submitAnswer: (data) =>
    api.post(
      "/attempts",
      data
    ),

};


/* ================================
   ANALYTICS
================================ */

export const analyticsAPI = {

  student: () =>
    api.get("/analytics/student/summary"),

  teacher: () =>
    api.get("/analytics/teacher/overview"),

  teacherNeedsRevision: () =>
    api.get("/analytics/teacher/needs-revision")
};


export default api;
