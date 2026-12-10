import React, { useCallback, useEffect, useState } from 'react';
import {
  CheckCircle2,
  Database,
  Lock,
  RefreshCw,
  Search,
  ShieldAlert,
  Trash2,
} from 'lucide-react';
import { apiRequest } from '../api/client';
import { useAuth } from '../context/AuthContext';

interface LgpdPolicy {
  retention_days: number;
  zero_storage_mode: boolean;
  max_upload_mb: number;
  auto_purge_enabled: boolean;
  updated_at: string;
  stored_xml_count: number;
  purged_xml_count: number;
  expired_pending_purge_count: number;
}

interface AuditLogEntry {
  id: string;
  user_email: string | null;
  user_role: string | null;
  action: string;
  resource_type: string;
  resource_id: string | null;
  ip_address: string | null;
  status: string;
  details_json: string | null;
  created_at: string;
}

interface PaginatedAuditLogs {
  total: number;
  page: number;
  page_size: number;
  items: AuditLogEntry[];
}

export const AuditLgpdPage: React.FC = () => {
  const { user } = useAuth();
  const isAdmin = user?.role === 'ADMIN';

  const [policy, setPolicy] = useState<LgpdPolicy | null>(null);
  const [retentionDays, setRetentionDays] = useState(30);
  const [zeroStorage, setZeroStorage] = useState(false);
  const [maxUploadMb, setMaxUploadMb] = useState(50);
  const [autoPurge, setAutoPurge] = useState(true);

  const [logs, setLogs] = useState<AuditLogEntry[]>([]);
  const [totalLogs, setTotalLogs] = useState(0);
  const [actionFilter, setActionFilter] = useState('');
  const [emailFilter, setEmailFilter] = useState('');

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [purging, setPurging] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams({ page: '1', page_size: '50' });
      if (actionFilter.trim()) params.set('action', actionFilter.trim());
      if (emailFilter.trim()) params.set('user_email', emailFilter.trim());

      const [pol, logRes] = await Promise.all([
        apiRequest<LgpdPolicy>('/api/audit-lgpd/policy'),
        apiRequest<PaginatedAuditLogs>(`/api/audit-lgpd/logs?${params.toString()}`),
      ]);
      setPolicy(pol);
      setRetentionDays(pol.retention_days);
      setZeroStorage(pol.zero_storage_mode);
      setMaxUploadMb(pol.max_upload_mb);
      setAutoPurge(pol.auto_purge_enabled);
      setLogs(logRes.items);
      setTotalLogs(logRes.total);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao carregar dados de segurança e LGPD.');
    } finally {
      setLoading(false);
    }
  }, [actionFilter, emailFilter]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleSavePolicy = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      const updated = await apiRequest<LgpdPolicy>('/api/audit-lgpd/policy', {
        method: 'PUT',
        body: JSON.stringify({
          retention_days: retentionDays,
          zero_storage_mode: zeroStorage,
          max_upload_mb: maxUploadMb,
          auto_purge_enabled: autoPurge,
        }),
      });
      setPolicy(updated);
      setMessage('Política de retenção LGPD atualizada e registrada na trilha de auditoria.');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao salvar política.');
    } finally {
      setSaving(false);
    }
  };

  const handlePurgeExpired = async () => {
    setPurging(true);
    setError(null);
    setMessage(null);
    try {
      const res = await apiRequest<{ purged_jobs_count: number; message: string }>(
        '/api/audit-lgpd/purge-expired',
        { method: 'POST' }
      );
      setMessage(res.message);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao executar expurgo.');
    } finally {
      setPurging(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h2 className="text-2xl font-bold text-slate-900">Segurança, Retenção & Conformidade LGPD</h2>
          <p className="text-sm text-slate-500 mt-0.5">
            Governança do cofre criptografado (AES-256-GCM), política de retenção/expurgo e trilha imutável de auditoria.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void loadAll()}
          className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 text-xs font-semibold shadow-sm"
        >
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          Atualizar
        </button>
      </div>

      {message && (
        <div className="p-3.5 rounded-xl bg-brand-50 border border-brand-200 text-brand-800 text-sm flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 text-brand-600 shrink-0" />
          <span>{message}</span>
        </div>
      )}
      {error && (
        <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-red-800 text-sm">
          {error}
        </div>
      )}

      {/* Vault Status Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex items-start gap-3">
          <div className="p-2.5 rounded-lg bg-brand-50 text-brand-700">
            <Lock className="w-5 h-5" />
          </div>
          <div>
            <p className="text-xs font-semibold text-slate-500 uppercase">XMLs no Cofre (AES-256-GCM)</p>
            <p className="text-2xl font-bold text-slate-900 mt-1">{policy?.stored_xml_count ?? 0}</p>
            <p className="text-xs text-slate-500">Armazenados criptografados em disco local</p>
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex items-start gap-3">
          <div className="p-2.5 rounded-lg bg-slate-100 text-slate-700">
            <Database className="w-5 h-5" />
          </div>
          <div>
            <p className="text-xs font-semibold text-slate-500 uppercase">XMLs Expurgados (LGPD)</p>
            <p className="text-2xl font-bold text-slate-900 mt-1">{policy?.purged_xml_count ?? 0}</p>
            <p className="text-xs text-slate-500">Apenas metadados anonimizados mantidos</p>
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex items-start gap-3">
          <div className="p-2.5 rounded-lg bg-amber-50 text-amber-700">
            <ShieldAlert className="w-5 h-5" />
          </div>
          <div className="flex-1">
            <p className="text-xs font-semibold text-slate-500 uppercase">Vencidos Pendentes de Expurgo</p>
            <p className="text-2xl font-bold text-amber-700 mt-1">
              {policy?.expired_pending_purge_count ?? 0}
            </p>
            {isAdmin && (
              <button
                type="button"
                disabled={purging}
                onClick={() => void handlePurgeExpired()}
                className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-red-700 hover:underline disabled:opacity-50"
              >
                <Trash2 className="w-3.5 h-3.5" />
                {purging ? 'Expurgando...' : 'Executar expurgo de vencidos agora'}
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Retention Policy Form */}
      <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
        <h3 className="text-sm font-bold text-slate-900 mb-1">Política de Retenção e Armazenamento</h3>
        <p className="text-xs text-slate-500 mb-4">
          Processamento 100% local (nenhum dado de beneficiário é transmitido a serviços externos ou IA).
        </p>

        <form onSubmit={handleSavePolicy} className="grid grid-cols-1 md:grid-cols-4 gap-4 items-end">
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">
              Prazo de Retenção (dias)
            </label>
            <input
              type="number"
              min={1}
              max={3650}
              disabled={!isAdmin}
              value={retentionDays}
              onChange={(e) => setRetentionDays(Number(e.target.value))}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm disabled:bg-slate-100"
            />
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">
              Limite de Upload (MB)
            </label>
            <input
              type="number"
              min={1}
              max={200}
              disabled={!isAdmin}
              value={maxUploadMb}
              onChange={(e) => setMaxUploadMb(Number(e.target.value))}
              className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm disabled:bg-slate-100"
            />
          </div>

          <div className="space-y-2 pb-1">
            <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
              <input
                type="checkbox"
                disabled={!isAdmin}
                checked={zeroStorage}
                onChange={(e) => setZeroStorage(e.target.checked)}
                className="rounded border-slate-300 text-brand-600"
              />
              Modo Zero-Storage (não gravar XML em disco)
            </label>
            <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
              <input
                type="checkbox"
                disabled={!isAdmin}
                checked={autoPurge}
                onChange={(e) => setAutoPurge(e.target.checked)}
                className="rounded border-slate-300 text-brand-600"
              />
              Habilitar expurgo de retenção vencida
            </label>
          </div>

          <div className="flex justify-end">
            {isAdmin && (
              <button
                type="submit"
                disabled={saving}
                className="px-5 py-2 rounded-lg bg-brand-700 hover:bg-brand-800 disabled:opacity-60 text-white text-xs font-semibold shadow-sm"
              >
                {saving ? 'Salvando...' : 'Salvar Política LGPD'}
              </button>
            )}
          </div>
        </form>
      </div>

      {/* Audit Trail */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-bold text-slate-900">
              Trilha de Auditoria ({totalLogs} evento(s))
            </h3>
            <p className="text-xs text-slate-500">
              Registro imutável de logins, uploads, visualizações/downloads de XML, alterações de catálogo e expurgos.
            </p>
          </div>

          <div className="flex flex-wrap gap-2">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5" />
              <input
                type="text"
                value={actionFilter}
                onChange={(e) => setActionFilter(e.target.value)}
                placeholder="Filtrar ação..."
                className="pl-8 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs w-44"
              />
            </div>
            <input
              type="text"
              value={emailFilter}
              onChange={(e) => setEmailFilter(e.target.value)}
              placeholder="Filtrar usuário..."
              className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs w-44"
            />
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs border-collapse">
            <thead>
              <tr className="bg-slate-50 uppercase text-slate-600 border-b border-slate-200">
                <th className="py-2.5 px-4">Data / Hora</th>
                <th className="py-2.5 px-4">Usuário</th>
                <th className="py-2.5 px-4">Ação</th>
                <th className="py-2.5 px-4">Recurso</th>
                <th className="py-2.5 px-4">IP</th>
                <th className="py-2.5 px-4">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {logs.map((log) => (
                <tr key={log.id} className="hover:bg-slate-50">
                  <td className="py-2.5 px-4 text-slate-600 whitespace-nowrap">
                    {new Date(log.created_at).toLocaleString('pt-BR')}
                  </td>
                  <td className="py-2.5 px-4 font-medium text-slate-800">
                    {log.user_email || 'Sistema'}
                    {log.user_role && (
                      <span className="ml-1.5 text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">
                        {log.user_role}
                      </span>
                    )}
                  </td>
                  <td className="py-2.5 px-4 font-mono font-semibold text-slate-800">
                    {log.action}
                  </td>
                  <td className="py-2.5 px-4 text-slate-600">
                    {log.resource_type}
                    {log.resource_id ? ` (${log.resource_id.slice(0, 8)})` : ''}
                  </td>
                  <td className="py-2.5 px-4 font-mono text-slate-500">{log.ip_address || '—'}</td>
                  <td className="py-2.5 px-4">
                    <span
                      className={`px-2 py-0.5 rounded font-semibold ${
                        log.status === 'SUCCESS'
                          ? 'bg-brand-100 text-brand-800'
                          : 'bg-red-100 text-red-800'
                      }`}
                    >
                      {log.status}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
