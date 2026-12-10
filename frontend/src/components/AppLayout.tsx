import React, { useState } from 'react';
import { NavLink, Outlet } from 'react-router-dom';
import {
  Activity,
  FileCheck2,
  History,
  LayoutDashboard,
  Lock,
  LogOut,
  MailCheck,
  Menu,
  RefreshCw,
  ShieldCheck,
  Users,
  X,
  BookOpen,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';

export interface NavItemConfig {
  to: string;
  label: string;
  icon: React.ReactNode;
  roles?: string[];
}

export const NAV_ITEMS: NavItemConfig[] = [
  {
    to: '/',
    label: 'Dashboard Principal',
    icon: <LayoutDashboard className="w-5 h-5" />,
  },
  {
    to: '/importar',
    label: 'Validar XML TISS',
    icon: <FileCheck2 className="w-5 h-5" />,
  },
  {
    to: '/historico',
    label: 'Histórico & Relatórios',
    icon: <History className="w-5 h-5" />,
  },
  {
    to: '/catalogo',
    label: 'Versões & Tabelas TUSS',
    icon: <BookOpen className="w-5 h-5" />,
  },
  {
    to: '/correcoes-erp',
    label: 'Correções ERP & E-mail',
    icon: <MailCheck className="w-5 h-5" />,
  },
  {
    to: '/central-ans',
    label: 'Central de Atualizações ANS',
    icon: <RefreshCw className="w-5 h-5" />,
  },
  {
    to: '/auditoria-lgpd',
    label: 'Segurança & LGPD',
    icon: <Lock className="w-5 h-5" />,
    roles: ['ADMIN', 'AUDITOR'],
  },
  {
    to: '/usuarios',
    label: 'Usuários & Sessões',
    icon: <Users className="w-5 h-5" />,
  },
];

interface AppLayoutProps {
  enabledRoutes?: string[];
}

export const AppLayout: React.FC<AppLayoutProps> = ({ enabledRoutes }) => {
  const { user, logout } = useAuth();
  const [mobileOpen, setMobileOpen] = useState(false);

  const visibleItems = NAV_ITEMS.filter((item) => {
    if (enabledRoutes && !enabledRoutes.includes(item.to)) {
      return false;
    }
    if (item.roles && user && !item.roles.includes(user.role)) {
      return false;
    }
    return true;
  });

  const roleBadgeColor: Record<string, string> = {
    ADMIN: 'bg-brand-100 text-brand-800 border-brand-200',
    AUDITOR: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    FATURISTA: 'bg-slate-100 text-slate-700 border-slate-200',
    LEITOR: 'bg-slate-100 text-slate-600 border-slate-200',
  };

  return (
    <div className="min-h-screen bg-slate-50 flex flex-col lg:flex-row">
      {/* Mobile Header */}
      <header className="lg:hidden bg-white border-b border-slate-200 px-4 py-3 flex items-center justify-between sticky top-0 z-30">
        <div className="flex items-center gap-2.5">
          <div className="w-9 h-9 rounded-lg bg-brand-700 text-white flex items-center justify-center shadow-sm">
            <ShieldCheck className="w-5 h-5" />
          </div>
          <div>
            <span className="font-bold text-slate-900 text-sm block leading-tight">
              Validador XML TISS
            </span>
            <span className="text-xs text-slate-500">Conformidade ANS</span>
          </div>
        </div>
        <button
          type="button"
          onClick={() => setMobileOpen(!mobileOpen)}
          className="p-2 rounded-lg text-slate-600 hover:bg-slate-100"
          aria-label="Alternar menu"
        >
          {mobileOpen ? <X className="w-6 h-6" /> : <Menu className="w-6 h-6" />}
        </button>
      </header>

      {/* Sidebar */}
      <aside
        className={`fixed inset-y-0 left-0 z-40 w-72 bg-white border-r border-slate-200 flex flex-col transform transition-transform duration-200 lg:translate-x-0 lg:static ${
          mobileOpen ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="p-6 border-b border-slate-100 flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-brand-700 text-white flex items-center justify-center shadow-sm">
            <ShieldCheck className="w-6 h-6" />
          </div>
          <div>
            <h1 className="font-bold text-slate-900 text-base leading-tight">
              Validador TISS
            </h1>
            <p className="text-xs text-slate-500 font-medium">
              Auditoria & Normas ANS
            </p>
          </div>
        </div>

        <nav className="flex-1 px-3 py-5 space-y-1 overflow-y-auto">
          {visibleItems.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.to === '/'}
              onClick={() => setMobileOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3.5 py-2.5 rounded-lg text-sm font-medium transition-colors ${
                  isActive
                    ? 'bg-brand-50 text-brand-800 border-l-4 border-brand-600 pl-2.5'
                    : 'text-slate-600 hover:bg-slate-50 hover:text-slate-900'
                }`
              }
            >
              {item.icon}
              <span>{item.label}</span>
            </NavLink>
          ))}
        </nav>

        {/* Footer User Info */}
        <div className="p-4 border-t border-slate-200 bg-slate-50/60">
          <div className="flex items-center justify-between mb-3">
            <div className="min-w-0">
              <p className="text-sm font-semibold text-slate-800 truncate">
                {user?.full_name}
              </p>
              <p className="text-xs text-slate-500 truncate">{user?.email}</p>
            </div>
            {user && (
              <span
                className={`text-[11px] font-semibold px-2 py-0.5 rounded border ${
                  roleBadgeColor[user.role] || 'bg-slate-100 text-slate-700'
                }`}
              >
                {user.role}
              </span>
            )}
          </div>
          <div className="flex items-center justify-between text-[11px] text-slate-500 mb-3">
            <span className="inline-flex items-center gap-1">
              <Activity className="w-3.5 h-3.5 text-brand-600" />
              Processamento 100% Local
            </span>
            <span>LGPD Ativo</span>
          </div>
          <button
            type="button"
            onClick={logout}
            className="w-full flex items-center justify-center gap-2 px-3 py-2 text-xs font-semibold text-slate-700 bg-white border border-slate-200 rounded-lg hover:bg-red-50 hover:text-red-700 hover:border-red-200 transition-colors"
          >
            <LogOut className="w-4 h-4" />
            Encerrar Sessão
          </button>
        </div>
      </aside>

      {/* Mobile Backdrop */}
      {mobileOpen && (
        <div
          className="fixed inset-0 bg-slate-900/40 z-30 lg:hidden"
          onClick={() => setMobileOpen(false)}
        />
      )}

      {/* Main Content */}
      <main className="flex-1 min-w-0 p-4 sm:p-6 lg:p-8">
        <div className="max-w-7xl mx-auto">
          <Outlet />
        </div>
      </main>
    </div>
  );
};
