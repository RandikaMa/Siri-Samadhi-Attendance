import { Suspense, lazy } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Loader2 } from "lucide-react";

import Login from "./pages/Login";
import ComingSoon from "./pages/ComingSoon";
import { AuthProvider } from "./context/AuthContext";
import { ToastProvider } from "./components/ui/toast";
import GuestRoute from "./components/GuestRoute";
import ProtectedRoute from "./components/ProtectedRoute";

const Dashboard = lazy(() => import("./pages/Dashboard"));
const StudentCreate = lazy(() => import("./pages/students/StudentCreate"));
const StudentDetails = lazy(() => import("./pages/students/StudentDetails"));
const StudentEdit = lazy(() => import("./pages/students/StudentEdit"));
const StudentsList = lazy(() => import("./pages/students/StudentsList"));
const SystemStatus = lazy(() => import("./pages/SystemStatus"));

function RouteFallback() {
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex min-h-screen items-center justify-center gap-2 text-sm text-muted-foreground"
    >
      <Loader2 className="size-5 animate-spin" aria-hidden />
      Loading…
    </div>
  );
}

function App() {
  return (
    <BrowserRouter>
      <ToastProvider>
        <AuthProvider>
          <Suspense fallback={<RouteFallback />}>
            <Routes>
              <Route element={<GuestRoute />}>
                <Route path="/" element={<Login />} />
              </Route>
              <Route element={<ProtectedRoute />}>
                <Route path="/dashboard" element={<Dashboard />} />
                <Route path="/students" element={<StudentsList />} />
                <Route path="/students/new" element={<StudentCreate />} />
                <Route path="/students/:id" element={<StudentDetails />} />
                <Route path="/students/:id/edit" element={<StudentEdit />} />
                <Route path="/attendance" element={<ComingSoon />} />
                <Route path="/system" element={<SystemStatus />} />
                <Route path="/settings" element={<ComingSoon />} />
                <Route path="/help" element={<ComingSoon />} />
              </Route>
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </Suspense>
        </AuthProvider>
      </ToastProvider>
    </BrowserRouter>
  );
}
export default App;
