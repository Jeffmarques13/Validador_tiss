import React, { FormEvent, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertTriangle, CheckCircle2, ChevronLeft, ChevronRight, Search, Trash2, XCircle } from 'lucide-react';
import { apiRequest } from '../api/client';
import type { PaginatedValidations } from '../types';

const PAGE_SIZE = 20;

function formatCurrency(value: string | null): string {
  if (value === null) return '—';
  const amount = Number(value);
  return Number.isFinite(amount)
    ? new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(amount)
    : value;
}

function statusLabel(status: string) {
  if (status === 'APROVADO') {
    return {
      label: 'Aprovado',
      className: 'bg-brand-100 text-brand-800',
      icon: <CheckCircle2 className="w-3.5 h-3.5" />,
    };
  }
  if (status === 'APROVADO_COM_ALERTAS') {
    return {
      label: 'Com alertas',
      className: 'bg-amber-100 text-amber-800',
      icon: <AlertTriangle className="w-3.5 h-3.5" />,
    };
  }
  return {
    label: 'Reprovado',
    className: 'bg-red-100 text-red-800',
    icon: <XCircle className="w-3.5 h-3.5" />,
  };
}

export const ValidationHistoryPage: React.FC = () => {
  const [data, setData] = useState<PaginatedValidations | null>(null);
  const [page, setPage] = useState(1);
  const [searchInput, setSearchInput] = useState('');
  const [search, setSearch] = useState('');
  const [status, setStatus] = useState('');
  const [loading, setLoading] = useState(true);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError(null);
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(PAGE_SIZE),
    });
    if (search) params.set('search', search);
    if (status) params.set('status', status);

    apiRequest<PaginatedValidations>(`/api/validations?${params.toString()}`)
      .then((response) => {
        if (active) setData(response);
      })
      .catch((err: unknown) => {
        if (active) setError(err instanceof Error ? err.message : 'Falha ao carregar o histórico.');
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
    };
  }, [page, search, status]);

  const handleSearch = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setPage(1);
    setSearch(searchInput.trim());
  };

  const deleteValidation = async (id: string, filename: string) => {
    if (!window.confirm(`Excluir permanentemente "${filename}", o XML e o resultado da validação? Esta ação não pode ser desfeita.`)) {
      return;
    }

    setDeletingId(id);
    setError(null);
    try {
      await apiRequest<{ deleted: boolean }>(`/api/validations/${id}`, { method: 'DELETE' });
      setData((current) =>
        current
          ? {
              ...current,
              total: Math.max(0, current.total - 1),
              items: current.items.filter((item) => item.id !== id),
            }
          : current
      );
      if (data?.items.length === 1 && page > 1) {
        setPage((current) => Math.max(1, current - 1));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao excluir a validação.');
    } finally {
      setDeletingId(null);
    }
  };

  const totalPages = Math.max(1, Math.ceil((data?.total ?? 0) / PAGE_SIZE));

  return (
    <div className="space-y-6">
      <header>
        <h2 className="text-2xl font-bold text-slate-900">Histórico de Validações</h2>
        <p className="mt-1 text-sm text-slate-500">
          Consulte análises anteriores e abra seus relatórios e arquivos XML.
        </p>
      </header>

      <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <form onSubmit={handleSearch} className="flex flex-col gap-3 sm:flex-row">
          <label className="relative min-w-0 flex-1">
            <span className="sr-only">Buscar por arquivo, lote ou tipo de mensagem</span>
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              value={searchInput}
              onChange={(event) => setSearchInput(event.target.value)}
              placeholder="Arquivo, número do lote ou mensagem"
              className="w-full rounded-lg border border-slate-300 py-2.5 pl-9 pr-3 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-100"
            />
          </label>
          <label>
            <span className="sr-only">Filtrar por status</span>
            <select
              value={status}
              onChange={(event) => {
                setPage(1);
                setStatus(event.target.value);
              }}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-700 sm:w-52"
            >
              <option value="">Todos os status</option>
              <option value="APROVADO">Aprovado</option>
              <option value="APROVADO_COM_ALERTAS">Com alertas</option>
              <option value="REPROVADO">Reprovado</option>
            </select>
          </label>
          <button
            type="submit"
            className="rounded-lg bg-brand-700 px-5 py-2.5 text-sm font-semibold text-white hover:bg-brand-800"
          >
            Buscar
          </button>
        </form>
      </section>

      {error && (
        <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">
          {error}
        </div>
      )}

      <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
          <h3 className="text-sm font-bold text-slate-900">
            {data ? `${data.total} validação(ões)` : 'Validações'}
          </h3>
          <span className="text-xs text-slate-500">Página {page} de {totalPages}</span>
        </div>

        {loading ? (
          <p className="p-8 text-center text-sm text-slate-500">Carregando histórico...</p>
        ) : data?.items.length ? (
          <>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-600">
                  <tr>
                    <th className="px-4 py-3">Arquivo</th>
                    <th className="px-4 py-3">Operadora</th>
                    <th className="px-4 py-3">Importado em</th>
                    <th className="px-4 py-3">Versão</th>
                    <th className="px-4 py-3">Mensagem / lote</th>
                    <th className="px-4 py-3 text-right">Valor</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3">Achados</th>
                    <th className="px-4 py-3">Relatório</th>
                    <th className="px-4 py-3">Ação</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {data.items.map((item) => {
                    const badge = statusLabel(item.status);
                    return (
                      <tr key={item.id} className="hover:bg-slate-50">
                        <td className="px-4 py-3">
                          <span className="block max-w-56 truncate font-semibold text-slate-800" title={item.original_filename}>
                            {item.original_filename}
                          </span>
                          <span className="text-xs text-slate-500">
                            {Math.ceil(item.file_size_bytes / 1024)} KB
                          </span>
                        </td>
                        <td className="px-4 py-3 text-xs text-slate-700">
                          {item.operator_name || (item.operator_registration_number
                            ? `Registro ANS ${item.operator_registration_number}`
                            : 'Não identificado')}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-600">
                          {new Date(item.imported_at).toLocaleString('pt-BR')}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 font-mono text-xs text-slate-700">
                          {item.detected_tiss_version || '—'}
                        </td>
                        <td className="px-4 py-3 text-xs text-slate-700">
                          <span className="block">{item.message_type}</span>
                          {item.lot_number && <span className="text-slate-500">Lote {item.lot_number}</span>}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-right text-xs text-slate-700">
                          {formatCurrency(item.informed_total_value)}
                        </td>
                        <td className="px-4 py-3">
                          <span className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-semibold ${badge.className}`}>
                            {badge.icon}{badge.label}
                          </span>
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-600">
                          {item.critical_errors_count + item.structural_errors_count + item.warnings_count}
                        </td>
                        <td className="px-4 py-3">
                          <Link
                            to={`/validacoes/${item.id}`}
                            className="whitespace-nowrap text-xs font-semibold text-brand-700 hover:underline"
                          >
                            Abrir detalhes
                          </Link>
                        </td>
                        <td className="px-4 py-3">
                          <button
                            type="button"
                            onClick={() => void deleteValidation(item.id, item.original_filename)}
                            disabled={deletingId === item.id}
                            aria-label={`Excluir validação de ${item.original_filename}`}
                            title="Excluir permanentemente XML e validação"
                            className="inline-flex items-center gap-1 rounded-lg border border-red-200 px-2.5 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                            {deletingId === item.id ? 'Excluindo...' : 'Excluir'}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <div className="flex items-center justify-between border-t border-slate-200 px-5 py-3">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => setPage((current) => Math.max(1, current - 1))}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
              >
                <ChevronLeft className="h-4 w-4" /> Anterior
              </button>
              <span className="text-xs text-slate-500">{page} / {totalPages}</span>
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => setPage((current) => Math.min(totalPages, current + 1))}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-2 text-xs font-semibold text-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
              >
                Próxima <ChevronRight className="h-4 w-4" />
              </button>
            </div>
          </>
        ) : (
          <p className="p-8 text-center text-sm text-slate-500">
            {search || status ? 'Nenhuma validação corresponde aos filtros.' : 'Ainda não há validações registradas.'}
          </p>
        )}
      </section>
    </div>
  );
};
