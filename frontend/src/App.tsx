import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext';
import { AppLayout } from './components/AppLayout';
import { LoginPage } from './pages/LoginPage';
import { DashboardPage } from './pages/DashboardPage';
import { UsersAndSessionsPage } from './pages/UsersAndSessionsPage';
import { ImportXmlPage } from './pages/ImportXmlPage';
import { ValidationDetailPage } from './pages/ValidationDetailPage';
import { ValidationHistoryPage } from './pages/ValidationHistoryPage';
import { CatalogPage } from './pages/CatalogPage';
import { AuditLgpdPage } from './pages/AuditLgpdPage';
import { ErpCorrectionsPage } from './pages/ErpCorrectionsPage';

const AppRoutes: React.FC = () => {
  const { user, loading } = useAuth();

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 text-slate-600 text-sm font-medium">
        Carregando ambiente seguro TISS...
      </div>
    );
  }

  if (!user) {
    return <LoginPage />;
  }

  return (
    <Routes>
      <Route element={<AppLayout enabledRoutes={['/', '/importar', '/historico', '/catalogo', '/correcoes-erp', '/auditoria-lgpd', '/usuarios']} />}>
        <Route path="/" element={<DashboardPage canImport={true} />} />
        <Route path="/importar" element={<ImportXmlPage />} />
        <Route path="/historico" element={<ValidationHistoryPage />} />
        <Route path="/catalogo" element={<CatalogPage />} />
        <Route path="/correcoes-erp" element={<ErpCorrectionsPage />} />
        <Route path="/auditoria-lgpd" element={<AuditLgpdPage />} />
        <Route path="/validacoes/:jobId" element={<ValidationDetailPage exportsEnabled />} />
        <Route path="/usuarios" element={<UsersAndSessionsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
};

export const App: React.FC = () => {
  return (
    <BrowserRouter>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </BrowserRouter>
  );
};

export default App;
