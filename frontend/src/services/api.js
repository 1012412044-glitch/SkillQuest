import axios from "axios";

const api = axios.create({
  // Prefer a configured API URL in split deployments. A same-origin default
  // works behind a production reverse proxy and through Vite's dev proxy.
  baseURL: import.meta.env.VITE_API_URL || "/api",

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

  resetPassword: (data) =>
    api.post("/auth/reset-password", data),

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
    api.get(`/subjects/${subjectId}/units`),

  getUnit: (unitId) =>
    api.get(`/subjects/units/${unitId}`)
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
    api.post(`/syllabi/${syllabusId}/analyze`, null, { timeout: 240000 }),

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
    api.post(`/topic-banks/${topicBankId}/generate`),

  prepareUnit: (unitId, options = {}) =>
    api.post(`/topic-banks/units/${unitId}/prepare`, options)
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
  recordTabSwitch: (attemptId, eventData) => api.post(`/attempts/${attemptId}/events`, { event: "tab_switch", ...eventData }),
  chooseDifficultyMode: (runId, choice) => api.post(`/runs/${runId}/difficulty-mode`, { choice }),
  chooseTopicDifficulty: (runId, topicId, choice) => api.post(`/runs/${runId}/topic-difficulty`, { topic_id: topicId, choice }),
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

  student: (subjectId) =>
    api.get("/analytics/student/summary", {
      params: subjectId ? { subject_id: subjectId } : undefined,
    }),

  teacherSubjects: () =>
    api.get("/analytics/teacher/subjects"),

  teacher: (subjectId) =>
    api.get("/analytics/teacher/overview", {
      params: { subject_id: subjectId },
    }),

  teacherNeedsRevision: (subjectId) =>
    api.get("/analytics/teacher/needs-revision", {
      params: { subject_id: subjectId },
    })
};


export default api;
