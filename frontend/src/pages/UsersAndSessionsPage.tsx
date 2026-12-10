import React, { useCallback, useEffect, useState } from 'react';
import { KeyRound, Laptop, Shield, UserPlus, Users, XCircle } from 'lucide-react';
import { apiRequest } from '../api/client';
import { useAuth } from '../context/AuthContext';
import type { RoleType, User, UserSessionInfo } from '../types';

export const UsersAndSessionsPage: React.FC = () => {
  const { user: currentUser } = useAuth();
  const canViewUsers = currentUser?.role === 'ADMIN' || currentUser?.role === 'AUDITOR';
  const isAdmin = currentUser?.role === 'ADMIN';

  const [sessions, setSessions] = useState<UserSessionInfo[]>([]);
  const [users, setUsers] = useState<User[]>([]);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Create User State
  const [newEmail, setNewEmail] = useState('');
  const [newName, setNewName] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [newRole, setNewRole] = useState<RoleType>('FATURISTA');

  // Change Password State
  const [curPwd, setCurPwd] = useState('');
  const [nextPwd, setNextPwd] = useState('');

  const loadData = useCallback(async () => {
    setError(null);
    try {
      const sess = await apiRequest<UserSessionInfo[]>('/api/auth/sessions');
      setSessions(sess);
      if (canViewUsers) {
        const usr = await apiRequest<User[]>('/api/auth/users');
        setUsers(usr);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao carregar dados de acesso.');
    }
  }, [canViewUsers]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setMessage(null);
    try {
      await apiRequest<User>('/api/auth/users', {
        method: 'POST',
        body: JSON.stringify({
          email: newEmail,
          full_name: newName,
          password: newPassword,
          role: newRole,
        }),
      });
      setNewEmail('');
      setNewName('');
      setNewPassword('');
      setMessage('Usuário criado com sucesso e registrado na auditoria.');
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao criar usuário.');
    }
  };

  const handleToggleUserActive = async (target: User) => {
    setError(null);
    setMessage(null);
    try {
      await apiRequest<User>(`/api/auth/users/${target.id}`, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: !target.is_active }),
      });
      setMessage(`Status de ${target.email} atualizado.`);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao atualizar usuário.');
    }
  };

  const handleRevokeSession = async (jti: string) => {
    setError(null);
    setMessage(null);
    try {
      await apiRequest(`/api/auth/sessions/${jti}`, { method: 'DELETE' });
      setMessage('Sessão revogada com sucesso.');
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao revogar sessão.');
    }
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setMessage(null);
    try {
      await apiRequest('/api/auth/change-password', {
        method: 'POST',
        body: JSON.stringify({ current_password: curPwd, new_password: nextPwd }),
      });
      setCurPwd('');
      setNextPwd('');
      setMessage('Sua senha foi alterada com sucesso.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao alterar senha.');
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-slate-900">Controle de Acesso, Perfis & Sessões</h2>
        <p className="text-sm text-slate-500 mt-0.5">
          Gestão RBAC por perfil (ADMIN, AUDITOR, FATURISTA, LEITOR), segurança de senha e sessões ativas.
        </p>
      </div>

      {error && (
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-red-800 text-sm">
          {error}
        </div>
      )}
      {message && (
        <div className="p-4 rounded-xl bg-brand-50 border border-brand-200 text-brand-800 text-sm">
          {message}
        </div>
      )}

      {/* Admin User Creation & Table */}
      {canViewUsers && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          {isAdmin && (
            <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
              <div className="flex items-center gap-2 mb-4">
                <UserPlus className="w-5 h-5 text-brand-600" />
                <h3 className="text-sm font-bold text-slate-900">Novo Usuário</h3>
              </div>
              <form onSubmit={handleCreateUser} className="space-y-3">
                <div>
                  <label className="block text-xs font-semibold text-slate-600 mb-1">
                    Nome Completo
                  </label>
                  <input
                    type="text"
                    required
                    value={newName}
                    onChange={(e) => setNewName(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-600 mb-1">E-mail</label>
                  <input
                    type="email"
                    required
                    value={newEmail}
                    onChange={(e) => setNewEmail(e.target.value)}
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-600 mb-1">
                    Perfil de Acesso (RBAC)
                  </label>
                  <select
                    value={newRole}
                    onChange={(e) => setNewRole(e.target.value as RoleType)}
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm bg-white"
                  >
                    <option value="FATURISTA">FATURISTA (Importar e Validar XML)</option>
                    <option value="AUDITOR">AUDITOR (Auditoria, Relatórios e Histórico Global)</option>
                    <option value="LEITOR">LEITOR (Consulta e Relatórios Próprios)</option>
                    <option value="ADMIN">ADMIN (Administração Completa e Aprovação ANS)</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-600 mb-1">
                    Senha Inicial (apenas 6 a 8 dígitos numéricos)
                  </label>
                  <input
                    type="password"
                    required
                    inputMode="numeric"
                    minLength={6}
                    maxLength={8}
                    pattern="\d{6,8}"
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value.replace(/\D/g, '').slice(0, 8))}
                    placeholder="Ex: 123456"
                    className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                  />
                </div>
                <button
                  type="submit"
                  className="w-full py-2 px-4 rounded-lg bg-brand-600 hover:bg-brand-700 text-white text-sm font-semibold"
                >
                  Cadastrar Usuário
                </button>
              </form>
            </div>
          )}

          <div
            className={`bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden ${
              isAdmin ? 'lg:col-span-2' : 'lg:col-span-3'
            }`}
          >
            <div className="px-5 py-4 border-b border-slate-200 flex items-center gap-2">
              <Users className="w-5 h-5 text-brand-600" />
              <h3 className="text-sm font-bold text-slate-900">Usuários Cadastrados</h3>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead>
                  <tr className="bg-slate-50 text-xs uppercase text-slate-600 border-b border-slate-200">
                    <th className="py-3 px-4">Nome</th>
                    <th className="py-3 px-4">E-mail</th>
                    <th className="py-3 px-4">Perfil</th>
                    <th className="py-3 px-4">Status</th>
                    {isAdmin && <th className="py-3 px-4 text-right">Ação</th>}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {users.map((u) => (
                    <tr key={u.id}>
                      <td className="py-3 px-4 font-medium text-slate-900">{u.full_name}</td>
                      <td className="py-3 px-4 text-slate-600">{u.email}</td>
                      <td className="py-3 px-4">
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-xs font-semibold bg-slate-100 text-slate-800">
                          <Shield className="w-3 h-3 text-brand-600" />
                          {u.role}
                        </span>
                      </td>
                      <td className="py-3 px-4">
                        {u.is_active ? (
                          <span className="text-xs font-semibold text-brand-700">Ativo</span>
                        ) : (
                          <span className="text-xs font-semibold text-red-600">Desativado</span>
                        )}
                      </td>
                      {isAdmin && (
                        <td className="py-3 px-4 text-right">
                          {u.id !== currentUser?.id && (
                            <button
                              type="button"
                              onClick={() => handleToggleUserActive(u)}
                              className="text-xs font-semibold text-slate-700 hover:text-brand-700 underline"
                            >
                              {u.is_active ? 'Desativar' : 'Reativar'}
                            </button>
                          )}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* Password & Active Sessions */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
          <div className="flex items-center gap-2 mb-4">
            <KeyRound className="w-5 h-5 text-brand-600" />
            <h3 className="text-sm font-bold text-slate-900">Alterar Minha Senha</h3>
          </div>
          <form onSubmit={handleChangePassword} className="space-y-3">
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">
                Senha Atual
              </label>
              <input
                type="password"
                required
                value={curPwd}
                onChange={(e) => setCurPwd(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-600 mb-1">
                Nova Senha (apenas 6 a 8 dígitos numéricos)
              </label>
              <input
                type="password"
                required
                inputMode="numeric"
                minLength={6}
                maxLength={8}
                pattern="\d{6,8}"
                value={nextPwd}
                onChange={(e) => setNextPwd(e.target.value.replace(/\D/g, '').slice(0, 8))}
                placeholder="Ex: 12345678"
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
            <button
              type="submit"
              className="w-full py-2 px-4 rounded-lg bg-slate-800 hover:bg-slate-900 text-white text-sm font-semibold"
            >
              Atualizar Senha
            </button>
          </form>
        </div>

        <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-200 flex items-center gap-2">
            <Laptop className="w-5 h-5 text-brand-600" />
            <h3 className="text-sm font-bold text-slate-900">Controle de Sessões da Conta</h3>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="bg-slate-50 text-xs uppercase text-slate-600 border-b border-slate-200">
                  <th className="py-3 px-4">Início</th>
                  <th className="py-3 px-4">IP</th>
                  <th className="py-3 px-4">Dispositivo</th>
                  <th className="py-3 px-4">Estado</th>
                  <th className="py-3 px-4 text-right">Ação</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {sessions.map((s) => (
                  <tr key={s.jti}>
                    <td className="py-3 px-4 text-xs text-slate-700">
                      {new Date(s.created_at).toLocaleString('pt-BR')}
                    </td>
                    <td className="py-3 px-4 font-mono text-xs text-slate-600">
                      {s.ip_address || 'Local'}
                    </td>
                    <td className="py-3 px-4 text-xs text-slate-500 max-w-xs truncate">
                      {s.user_agent || 'Navegador Web'}
                    </td>
                    <td className="py-3 px-4 text-xs">
                      {s.revoked_at ? (
                        <span className="text-slate-400 font-medium">Revogada</span>
                      ) : s.is_current ? (
                        <span className="text-brand-700 font-bold">Sessão Atual</span>
                      ) : (
                        <span className="text-emerald-600 font-semibold">Ativa</span>
                      )}
                    </td>
                    <td className="py-3 px-4 text-right">
                      {!s.revoked_at && !s.is_current && (
                        <button
                          type="button"
                          onClick={() => handleRevokeSession(s.jti)}
                          className="inline-flex items-center gap-1 text-xs font-semibold text-red-600 hover:text-red-700"
                        >
                          <XCircle className="w-3.5 h-3.5" />
                          Revogar
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
};
