import { Navigate, Outlet } from "react-router-dom";
import { Loader2 } from "lucide-react";
import { useAuth } from "@/context/auth-context";

const ProtectedRoute = () => {
    const { user, loading } = useAuth();

    if (loading) {
        return (
            <div
                role="status"
                aria-live="polite"
                className="flex min-h-screen items-center justify-center gap-2 text-sm text-muted-foreground"
            >
                <Loader2 className="size-5 animate-spin" aria-hidden />
                Checking authentication...
            </div>
        );
    }

    if (!user) {
        return <Navigate to="/" replace />;
    }

    return <Outlet />;
};

export default ProtectedRoute;
