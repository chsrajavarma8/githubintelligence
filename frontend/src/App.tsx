import { lazy, Suspense } from "react";
import { Link, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import { EmptyState, Loading } from "./components/ui";

// Each page is its own chunk, so the first load only downloads the page being opened.
const HomePage = lazy(() => import("./pages/Home"));
const ProjectsPage = lazy(() => import("./pages/Projects"));
const ProjectDetailPage = lazy(() => import("./pages/ProjectDetail"));
const IssuesPage = lazy(() => import("./pages/Issues"));
const PullRequestsPage = lazy(() => import("./pages/PullRequests"));
const PullDetailPage = lazy(() => import("./pages/PullDetail"));
const CIPage = lazy(() => import("./pages/CI"));
const CleanupPage = lazy(() => import("./pages/Cleanup"));
const InsightsPage = lazy(() => import("./pages/Insights"));
const CommandsPage = lazy(() => import("./pages/Commands"));
const NotificationsPage = lazy(() => import("./pages/Notifications"));
const SettingsPage = lazy(() => import("./pages/Settings"));

const page = (el: React.ReactNode) => <Suspense fallback={<Loading />}>{el}</Suspense>;

export default function App() {
  return (
      <Routes>
        <Route element={<Layout />}>
          <Route index element={page(<HomePage />)} />
          <Route path="projects" element={page(<ProjectsPage />)} />
          <Route path="projects/:id" element={page(<ProjectDetailPage />)} />
          <Route path="issues" element={page(<IssuesPage />)} />
          <Route path="pulls" element={page(<PullRequestsPage />)} />
          <Route path="pulls/:id" element={page(<PullDetailPage />)} />
          <Route path="ci" element={page(<CIPage />)} />
          <Route path="cleanup" element={page(<CleanupPage />)} />
          <Route path="insights" element={page(<InsightsPage />)} />
          <Route path="commands" element={page(<CommandsPage />)} />
          <Route path="notifications" element={page(<NotificationsPage />)} />
          <Route path="settings" element={page(<SettingsPage />)} />
          <Route path="*" element={<EmptyState title="Page not found" action={<Link to="/" className="text-accent">Go home</Link>} />} />
        </Route>
      </Routes>
  );
}
