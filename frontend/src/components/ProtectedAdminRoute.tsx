import { useEffect, type ReactNode } from "react";
import { Loader2 } from "lucide-react";
import { useAuth } from "../context/AuthContext";

interface AdminRouteProps {
  onRedirect: () => void;
  children: ReactNode;
}

export function AdminRoute({ onRedirect, children }: AdminRouteProps) {
  const { user, loading } = useAuth();
  const isAdmin = user?.is_admin === true;

  useEffect(() => {
    if (!loading && !isAdmin) {
      onRedirect();
    }
  }, [loading, isAdmin, onRedirect]);

  if (loading) {
    return (
      <div className="flex items-center justify-center py-24 text-slate-500">
        <Loader2 className="mr-2 h-5 w-5 animate-spin text-indigo-600" />
        Verifying admin access...
      </div>
    );
  }

  if (!isAdmin) {
    return null;
  }

  return <>{children}</>;
}

export default AdminRoute;
