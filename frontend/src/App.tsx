import { Navigate, Route, Routes } from "react-router-dom";
import { AdminDashboard } from "@/admin/AdminDashboard";
import { DaybookPage } from "@/admin/DaybookPage";
import { InvoiceListPage } from "@/admin/InvoiceListPage";
import { LogsPage } from "@/admin/LogsPage";
import { SettingsPage } from "@/admin/SettingsPage";
import { UsersPage } from "@/admin/UsersPage";
import { FullPageSpinner, RequireAuth, RequireRole } from "@/components/ProtectedRoute";
import { homeFor, useAuth } from "@/hooks/useAuth";
import { AdminLayout } from "@/layouts/AdminLayout";
import { UserLayout } from "@/layouts/UserLayout";
import { LoginPage } from "@/pages/LoginPage";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { UserDashboard } from "@/user/UserDashboard";
import { MyInvoicesPage } from "@/user/MyInvoicesPage";
import { BulkUploadPage } from "@/user/BulkUploadPage";
import { BatchHistoryPage } from "@/user/BatchHistoryPage";
import { NewInvoicePage } from "@/user/workflow/NewInvoicePage";

function Root() {
  const { user, loading } = useAuth();
  if (loading) return <FullPageSpinner />;
  return <Navigate to={user ? homeFor(user.role) : "/login"} replace />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Root />} />
      <Route path="/login" element={<LoginPage />} />

      <Route element={<RequireAuth />}>
        <Route element={<RequireRole role="admin" />}>
          <Route path="/admin" element={<AdminLayout />}>
            <Route index element={<AdminDashboard />} />
            <Route path="new-invoice" element={<NewInvoicePage />} />
            <Route path="bulk-upload" element={<BulkUploadPage />} />
            <Route path="bulk-history" element={<BatchHistoryPage />} />
            <Route path="invoices" element={<InvoiceListPage />} />
            <Route path="daybook" element={<DaybookPage />} />
            <Route path="pdfs" element={<InvoiceListPage pdfOnly />} />
            <Route path="users" element={<UsersPage />} />
            <Route path="settings" element={<SettingsPage />} />
            <Route path="logs" element={<LogsPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Route>
        <Route element={<RequireRole role="user" />}>
          <Route path="/app" element={<UserLayout />}>
            <Route index element={<UserDashboard />} />
            <Route path="new-invoice" element={<NewInvoicePage />} />
            <Route path="bulk-upload" element={<BulkUploadPage />} />
            <Route path="bulk-history" element={<BatchHistoryPage />} />
            <Route path="invoices" element={<MyInvoicesPage />} />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Route>
      </Route>
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}
