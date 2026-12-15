import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider } from "./auth/AuthContext";
import { AppShell, RequireRole } from "./components/AppShell";
import "./index.css";
import { AccountPage } from "./pages/Account";
import { AdminPage } from "./pages/Admin";
import { Login, Register, SsoCallback } from "./pages/Auth";
import { Capture } from "./pages/Capture";
import { CompetencyProfile } from "./pages/Competency";
import { ExpertDashboard } from "./pages/ExpertDashboard";
import Landing from "./pages/Landing";
import { LearnerDashboard } from "./pages/LearnerDashboard";
import { OrgDashboard } from "./pages/Org";
import { ReportPage } from "./pages/Report";
import Review from "./pages/Review";
import { SkillDetailPage } from "./pages/SkillDetail";
import { SkillLibrary } from "./pages/SkillLibrary";
import Workspace from "./pages/Workspace";

const staff = ["expert", "admin"] as const;

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AuthProvider>
      <BrowserRouter>
        <Routes>
          <Route path="/" element={<Landing />} />
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route path="/sso/callback" element={<SsoCallback />} />
          <Route path="/app" element={<AppShell />}>
            <Route index element={<LearnerDashboard />} />
            <Route path="skills" element={<SkillLibrary />} />
            <Route path="skills/:id" element={<SkillDetailPage />} />
            <Route path="skills/:id/review" element={<RequireRole roles={[...staff]}><Review /></RequireRole>} />
            <Route path="sessions/:id" element={<Workspace />} />
            <Route path="reports/:id" element={<ReportPage />} />
            <Route path="competency" element={<CompetencyProfile />} />
            <Route path="expert" element={<RequireRole roles={[...staff]}><ExpertDashboard /></RequireRole>} />
            <Route path="capture" element={<RequireRole roles={[...staff]}><Capture /></RequireRole>} />
            <Route path="org" element={<RequireRole roles={[...staff]}><OrgDashboard /></RequireRole>} />
            <Route path="admin" element={<RequireRole roles={["admin"]}><AdminPage /></RequireRole>} />
            <Route path="account" element={<AccountPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  </StrictMode>,
);
