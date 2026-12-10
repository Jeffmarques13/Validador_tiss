import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Database,
  FileCode2,
  FilePlus2,
  Layers,
  RefreshCw,
  ShieldAlert,
  TrendingUp,
  XCircle,
} from 'lucide-react';
import { apiRequest } from '../api/client';
import type { DashboardSummary } from '../types';

function formatCurrencyBRL(value: string | number | null | undefined): string {
  const num = Number(value || 0);
  return new Intl.NumberFormat('pt-BR', {
    style: 'currency',
    currency: 'BRL',
  }).format(Number.isFinite(num) ? num : 0);
}

function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return 'Não registrado';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString('pt-BR');
}

export const DashboardPage: React.FC<{ canImport?: boolean }> = ({ canImport = false }) => {
  const [data, setData] = useState<DashboardSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadSummary = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<DashboardSummary>('/api/dashboard/summary');
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao carregar indicadores.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadSummary();
  }, [loadSummary]);

  const statusBadge = (status: string) => {
    switch (status) {
      case 'APROVADO':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-brand-100 text-brand-800">
            <CheckCircle2 className="w-3.5 h-3.5" /> Aprovado
          </span>
        );
      case 'APROVADO_COM_ALERTAS':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-100 text-amber-800">
            <AlertTriangle className="w-3.5 h-3.5" /> Com Alertas
          </span>
        );
      default:
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-red-100 text-red-800">
            <XCircle className="w-3.5 h-3.5" /> Reprovado
          </span>
        );
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold text-slate-900">Dashboard Operacional TISS</h2>
          <p className="text-sm text-slate-500 mt-0.5">
            Indicadores reais de conformidade estrutural, financeira e atualização normativa ANS.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={loadSummary}
            disabled={loading}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 text-sm font-medium shadow-sm"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            Atualizar
          </button>
          {canImport && (
            <Link
              to="/importar"
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-brand-600 hover:bg-brand-700 text-white text-sm font-semibold shadow-sm"
            >
              <FilePlus2 className="w-4 h-4" />
              Importar XML TISS
            </Link>
          )}
        </div>
      </div>

      {error && (
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-red-800 text-sm">
          {error}
        </div>
      )}

      {/* Primary KPI Grid (6 Operational Indicators) */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <div className="flex items-center justify-between text-slate-500 text-xs font-semibold uppercase">
            <span>Total XML Analisados</span>
            <FileCode2 className="w-4 h-4 text-brand-600" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900">
            {data ? data.total_xml_analyzed : '—'}
          </p>
          <p className="text-xs text-slate-500 mt-1">Arquivos processados</p>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <div className="flex items-center justify-between text-slate-500 text-xs font-semibold uppercase">
            <span>XML Aprovados</span>
            <CheckCircle2 className="w-4 h-4 text-brand-600" />
          </div>
          <p className="mt-2 text-2xl font-bold text-brand-700">
            {data ? data.xml_approved : '—'}
          </p>
          <p className="text-xs text-slate-500 mt-1">Sem erros ou alertas</p>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <div className="flex items-center justify-between text-slate-500 text-xs font-semibold uppercase">
            <span>XML com Alertas</span>
            <AlertTriangle className="w-4 h-4 text-amber-500" />
          </div>
          <p className="mt-2 text-2xl font-bold text-amber-600">
            {data ? data.xml_with_warnings : '—'}
          </p>
          <p className="text-xs text-slate-500 mt-1">Aprovados com ressalvas</p>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <div className="flex items-center justify-between text-slate-500 text-xs font-semibold uppercase">
            <span>XML com Erros</span>
            <XCircle className="w-4 h-4 text-red-500" />
          </div>
          <p className="mt-2 text-2xl font-bold text-red-600">
            {data ? data.xml_with_errors : '—'}
          </p>
          <p className="text-xs text-slate-500 mt-1">Risco de rejeição/glosa</p>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <div className="flex items-center justify-between text-slate-500 text-xs font-semibold uppercase">
            <span>Conformidade</span>
            <TrendingUp className="w-4 h-4 text-brand-600" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900">
            {data ? `${data.conformity_percentage.toFixed(1)}%` : '—'}
          </p>
          <p className="text-xs text-slate-500 mt-1">Taxa de aprovação XSD/TUSS</p>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <div className="flex items-center justify-between text-slate-500 text-xs font-semibold uppercase">
            <span>Guias Analisadas</span>
            <Layers className="w-4 h-4 text-brand-600" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900">
            {data ? data.total_guides_analyzed : '—'}
          </p>
          <p className="text-xs text-slate-500 mt-1 truncate">
            {data ? formatCurrencyBRL(data.total_informed_value) : 'R$ 0,00'}
          </p>
        </div>
      </div>

      {/* Normative ANS Governance Indicators (4 Required ANS Cards) */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex items-start gap-3.5">
          <div className="p-2.5 rounded-lg bg-brand-50 text-brand-700">
            <FileCode2 className="w-5 h-5" />
          </div>
          <div>
            <p className="text-xs font-semibold text-slate-500 uppercase">
              Versão TISS Mais Recente
            </p>
            <p className="text-base font-bold text-slate-900 mt-0.5">
              {data?.latest_tiss_version ? `TISS ${data.latest_tiss_version}` : 'Aguardando carga'}
            </p>
            <p className="text-xs text-slate-500">
              {data?.latest_tiss_competence
                ? `Competência ${data.latest_tiss_competence}`
                : 'Catálogo de Comunicação'}
            </p>
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex items-start gap-3.5">
          <div className="p-2.5 rounded-lg bg-brand-50 text-brand-700">
            <Database className="w-5 h-5" />
          </div>
          <div>
            <p className="text-xs font-semibold text-slate-500 uppercase">
              Última Atualização TUSS
            </p>
            <p className="text-sm font-bold text-slate-900 mt-0.5">
              {data?.last_tuss_competence || 'Aguardando carga'}
            </p>
            <p className="text-xs text-slate-500">
              {data?.last_tuss_update_at
                ? formatDateTime(data.last_tuss_update_at)
                : `${data?.active_tuss_terms_tables ?? 0} tabelas ativas`}
            </p>
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex items-start gap-3.5">
          <div className="p-2.5 rounded-lg bg-slate-100 text-slate-700">
            <Clock className="w-5 h-5" />
          </div>
          <div>
            <p className="text-xs font-semibold text-slate-500 uppercase">
              Última Consulta à ANS
            </p>
            <p className="text-sm font-bold text-slate-900 mt-0.5">
              {data?.last_ans_check_at ? formatDateTime(data.last_ans_check_at) : 'Não executada'}
            </p>
            <p className="text-xs text-slate-500">
              Status: {data?.last_ans_check_status || 'Pendente'}
            </p>
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex items-start gap-3.5">
          <div
            className={`p-2.5 rounded-lg ${
              (data?.pending_ans_approvals ?? 0) > 0
                ? 'bg-amber-50 text-amber-700'
                : 'bg-brand-50 text-brand-700'
            }`}
          >
            <ShieldAlert className="w-5 h-5" />
          </div>
          <div>
            <p className="text-xs font-semibold text-slate-500 uppercase">
              Atualizações Pendentes
            </p>
            <p className="text-base font-bold text-slate-900 mt-0.5">
              {data?.pending_ans_approvals ?? 0} pacote(s)
            </p>
            <p className="text-xs text-slate-500">Aprovação administrativa</p>
          </div>
        </div>
      </div>

      {/* Objective Charts Row */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Status Distribution Visual Bar */}
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
          <h3 className="text-sm font-bold text-slate-900 mb-1">
            Distribuição de Conformidade dos Arquivos XML
          </h3>
          <p className="text-xs text-slate-500 mb-4">
            Proporção real entre arquivos aprovados, aprovados com alertas e reprovados.
          </p>

          {data && data.total_xml_analyzed > 0 ? (
            <div className="space-y-4">
              <div className="h-4 w-full rounded-full bg-slate-100 overflow-hidden flex">
                <div
                  style={{
                    width: `${(data.xml_approved / data.total_xml_analyzed) * 100}%`,
                  }}
                  className="bg-brand-600 h-full transition-all"
                  title={`Aprovados: ${data.xml_approved}`}
                />
                <div
                  style={{
                    width: `${(data.xml_with_warnings / data.total_xml_analyzed) * 100}%`,
                  }}
                  className="bg-amber-400 h-full transition-all"
                  title={`Com Alertas: ${data.xml_with_warnings}`}
                />
                <div
                  style={{
                    width: `${(data.xml_with_errors / data.total_xml_analyzed) * 100}%`,
                  }}
                  className="bg-red-500 h-full transition-all"
                  title={`Reprovados: ${data.xml_with_errors}`}
                />
              </div>

              <div className="grid grid-cols-3 gap-3 text-xs">
                <div className="p-2.5 rounded-lg bg-brand-50/70 border border-brand-100">
                  <span className="text-slate-600 block">Aprovados</span>
                  <span className="font-bold text-brand-800 text-base">
                    {data.xml_approved} (
                    {((data.xml_approved / data.total_xml_analyzed) * 100).toFixed(1)}%)
                  </span>
                </div>
                <div className="p-2.5 rounded-lg bg-amber-50/70 border border-amber-100">
                  <span className="text-slate-600 block">Com Alertas</span>
                  <span className="font-bold text-amber-800 text-base">
                    {data.xml_with_warnings} (
                    {((data.xml_with_warnings / data.total_xml_analyzed) * 100).toFixed(1)}%)
                  </span>
                </div>
                <div className="p-2.5 rounded-lg bg-red-50/70 border border-red-100">
                  <span className="text-slate-600 block">Reprovados</span>
                  <span className="font-bold text-red-800 text-base">
                    {data.xml_with_errors} (
                    {((data.xml_with_errors / data.total_xml_analyzed) * 100).toFixed(1)}%)
                  </span>
                </div>
              </div>
            </div>
          ) : (
            <div className="py-8 text-center text-sm text-slate-500 bg-slate-50 rounded-lg border border-dashed border-slate-200">
              Nenhum arquivo XML foi submetido para validação até o momento.
            </div>
          )}
        </div>

        {/* Findings by Category Bar Chart */}
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm">
          <h3 className="text-sm font-bold text-slate-900 mb-1">
            Críticas e Inconsistências por Categoria
          </h3>
          <p className="text-xs text-slate-500 mb-4">
            Incidência acumulada de críticas XSD, TUSS, financeiras e de regras de negócio.
          </p>

          {data && data.findings_by_category.length > 0 ? (
            <div className="space-y-3">
              {(() => {
                const maxCount = Math.max(...data.findings_by_category.map((c) => c.count), 1);
                return data.findings_by_category.map((item) => (
                  <div key={item.category}>
                    <div className="flex justify-between text-xs font-medium text-slate-700 mb-1">
                      <span>{item.category}</span>
                      <span className="font-bold">{item.count} ocorrência(s)</span>
                    </div>
                    <div className="h-2.5 w-full bg-slate-100 rounded-full overflow-hidden">
                      <div
                        className="h-full bg-brand-600 rounded-full"
                        style={{ width: `${Math.max((item.count / maxCount) * 100, 4)}%` }}
                      />
                    </div>
                  </div>
                ));
              })()}
            </div>
          ) : (
            <div className="py-8 text-center text-sm text-slate-500 bg-slate-50 rounded-lg border border-dashed border-slate-200">
              Sem críticas registradas na base de dados.
            </div>
          )}
        </div>
      </div>

      {/* Recent Validations History Table */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
          <div>
            <h3 className="text-sm font-bold text-slate-900">Últimas Validações Realizadas</h3>
            <p className="text-xs text-slate-500">
              Histórico recente de lotes e guias XML TISS auditados.
            </p>
          </div>
          {canImport && data && data.recent_validations.length > 0 && (
            <Link
              to="/historico"
              className="text-xs font-semibold text-brand-700 hover:text-brand-800"
            >
              Ver histórico completo →
            </Link>
          )}
        </div>

        {data && data.recent_validations.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-sm">
              <thead>
                <tr className="bg-slate-50 text-slate-600 text-xs uppercase border-b border-slate-200">
                  <th className="py-3 px-4 font-semibold">Arquivo</th>
                  <th className="py-3 px-4 font-semibold">Versão TISS</th>
                  <th className="py-3 px-4 font-semibold">Tipo / Modalidade</th>
                  <th className="py-3 px-4 font-semibold text-right">Guias</th>
                  <th className="py-3 px-4 font-semibold text-right">Valor Informado</th>
                  <th className="py-3 px-4 font-semibold">Status</th>
                  <th className="py-3 px-4 font-semibold">Data</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.recent_validations.map((item) => (
                  <tr key={item.id} className="hover:bg-slate-50/80">
                    <td className="py-3 px-4 font-medium text-slate-900">
                      {canImport ? (
                        <Link
                          to={`/validacoes/${item.id}`}
                          className="text-brand-700 hover:underline"
                        >
                          {item.original_filename}
                        </Link>
                      ) : (
                        item.original_filename
                      )}
                    </td>
                    <td className="py-3 px-4 text-slate-700 font-mono text-xs">
                      {item.detected_tiss_version || 'N/I'}
                    </td>
                    <td className="py-3 px-4 text-slate-600 text-xs">
                      <span className="font-medium text-slate-800">{item.message_type}</span>
                      {item.guide_type ? ` • ${item.guide_type}` : ''}
                    </td>
                    <td className="py-3 px-4 text-right text-slate-700">{item.guides_count}</td>
                    <td className="py-3 px-4 text-right text-slate-700 font-medium">
                      {item.informed_total_value !== null
                        ? formatCurrencyBRL(item.informed_total_value)
                        : '—'}
                    </td>
                    <td className="py-3 px-4">{statusBadge(item.status)}</td>
                    <td className="py-3 px-4 text-slate-500 text-xs">
                      {formatDateTime(item.imported_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-8 text-center">
            <p className="text-sm text-slate-600 font-medium">
              Nenhuma validação registrada no banco de dados.
            </p>
            <p className="text-xs text-slate-500 mt-1">
              Assim que arquivos XML TISS forem importados, os resultados reais aparecerão aqui.
            </p>
          </div>
        )}
      </div>
    </div>
  );
};
