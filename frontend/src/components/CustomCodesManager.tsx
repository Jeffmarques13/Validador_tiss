import React, { useCallback, useEffect, useRef, useState } from 'react';
import { FileUp, PlusCircle, Search, ShieldCheck, Trash2 } from 'lucide-react';
import { apiRequest } from '../api/client';
import { useAuth } from '../context/AuthContext';

interface CustomCodeItem {
  id: string;
  operator_ans_code: string | null;
  table_code: string;
  code: string;
  description: string;
  start_validity: string | null;
  end_validity: string | null;
  notes: string | null;
  created_at: string;
}

interface BulkImportResult {
  imported: number;
  updated: number;
  skipped: number;
  errors: string[];
}

const TABLE_OPTIONS = [
  { value: '00', label: '00 — Tabela Própria das Operadoras' },
  { value: '18', label: '18 — Diárias, Taxas e Gases (Exceção)' },
  { value: '19', label: '19 — Materiais e OPME (Exceção)' },
  { value: '20', label: '20 — Medicamentos (Exceção)' },
  { value: '22', label: '22 — Procedimentos e Eventos (Exceção)' },
  { value: '90', label: '90 — Tabela Própria Pacote Odonto' },
  { value: '98', label: '98 — Tabela Própria de Pacotes' },
  { value: '99', label: '99 — Tabela Própria Legado' },
];

export const CustomCodesManager: React.FC = () => {
  const { user } = useAuth();
  const canEdit = user && ['ADMIN', 'AUDITOR', 'FATURISTA'].includes(user.role);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [items, setItems] = useState<CustomCodeItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState('');
  const [filterTable, setFilterTable] = useState('');

  // Manual form
  const [operatorAns, setOperatorAns] = useState('');
  const [tableCode, setTableCode] = useState('00');
  const [code, setCode] = useState('');
  const [description, setDescription] = useState('');
  const [startValidity, setStartValidity] = useState('');
  const [endValidity, setEndValidity] = useState('');
  const [saving, setSaving] = useState(false);

  // Bulk import
  const [importingFile, setImportingFile] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadItems = useCallback(async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (search.trim()) params.set('search', search.trim());
      if (filterTable) params.set('table_code', filterTable);
      const qs = params.toString() ? `?${params.toString()}` : '';
      const rows = await apiRequest<CustomCodeItem[]>(`/api/catalog/custom-codes${qs}`);
      setItems(rows);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao listar códigos próprios.');
    } finally {
      setLoading(false);
    }
  }, [search, filterTable]);

  useEffect(() => {
    void loadItems();
  }, [loadItems]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setFeedback(null);
    try {
      await apiRequest<CustomCodeItem>('/api/catalog/custom-codes', {
        method: 'POST',
        body: JSON.stringify({
          operator_ans_code: operatorAns.trim() || null,
          table_code: tableCode,
          code: code.trim(),
          description: description.trim(),
          start_validity: startValidity || null,
          end_validity: endValidity || null,
        }),
      });
      setCode('');
      setDescription('');
      setFeedback('Código próprio / exceção cadastrado com sucesso.');
      await loadItems();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao cadastrar código.');
    } finally {
      setSaving(false);
    }
  };

  const handleBulkImport = async (file: File) => {
    setImportingFile(true);
    setError(null);
    setFeedback(null);
    try {
      const formData = new FormData();
      formData.append('file', file);
      const params = new URLSearchParams();
      if (operatorAns.trim()) params.set('default_operator_ans_code', operatorAns.trim());
      if (tableCode) params.set('default_table_code', tableCode);
      const qs = params.toString() ? `?${params.toString()}` : '';
      const res = await apiRequest<BulkImportResult>(`/api/catalog/custom-codes/import${qs}`, {
        method: 'POST',
        body: formData,
      });
      const errNote = res.errors.length ? ` (${res.errors.length} linha(s) com erro)` : '';
      setFeedback(
        `Importação concluída: ${res.imported} novo(s), ${res.updated} atualizado(s), ${res.skipped} ignorado(s)${errNote}.`
      );
      await loadItems();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao importar arquivo CSV/Excel.');
    } finally {
      setImportingFile(false);
    }
  };

  const handleDelete = async (id: string) => {
    setError(null);
    setFeedback(null);
    try {
      await apiRequest(`/api/catalog/custom-codes/${id}`, { method: 'DELETE' });
      setFeedback('Código removido da base de exceções.');
      await loadItems();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao remover código.');
    }
  };

  return (
    <section className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
      <div className="border-b border-slate-200 px-5 py-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-5 w-5 text-brand-700" />
            <h3 className="text-base font-bold text-slate-900">
              Códigos Próprios & Exceções por Operadora
            </h3>
          </div>
          <p className="text-xs text-slate-500 mt-1">
            Cadastre códigos contratuais de Tabelas Próprias (00, 90, 98, 99) ou exceções acordadas
            em tabelas oficiais (18, 19, 20, 22) para que o validador os reconheça sem alertas repetidos.
          </p>
        </div>

        {canEdit && (
          <div className="flex items-center gap-2">
            <input
              ref={fileInputRef}
              type="file"
              accept=".csv,.txt,.xlsx,.xls,.pdf"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) void handleBulkImport(f);
                e.target.value = '';
              }}
            />
            <button
              type="button"
              disabled={importingFile}
              onClick={() => fileInputRef.current?.click()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-brand-200 bg-brand-50 px-3.5 py-2 text-xs font-semibold text-brand-800 hover:bg-brand-100 disabled:opacity-60"
            >
              <FileUp className="h-4 w-4" />
              {importingFile ? 'Importando...' : 'Importar CSV / Excel (.xlsx)'}
            </button>
          </div>
        )}
      </div>

      <div className="p-5 space-y-5">
        {feedback && (
          <div className="rounded-lg border border-brand-200 bg-brand-50 p-3 text-xs font-medium text-brand-800">
            {feedback}
          </div>
        )}
        {error && (
          <div className="rounded-lg border border-red-200 bg-red-50 p-3 text-xs font-medium text-red-800">
            {error}
          </div>
        )}

        {canEdit && (
          <form
            onSubmit={handleCreate}
            className="grid grid-cols-1 md:grid-cols-6 gap-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4"
          >
            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
                Registro ANS (Opcional)
              </label>
              <input
                type="text"
                value={operatorAns}
                onChange={(e) => setOperatorAns(e.target.value)}
                placeholder="Vazio = Todas"
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
              />
            </div>

            <div className="md:col-span-2">
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
                Tabela
              </label>
              <select
                value={tableCode}
                onChange={(e) => setTableCode(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
              >
                {TABLE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
                Código *
              </label>
              <input
                type="text"
                required
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="Ex: 00010014"
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-mono"
              />
            </div>

            <div className="md:col-span-2">
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
                Descrição *
              </label>
              <input
                type="text"
                required
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Descrição contratual do item/pacote"
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
              />
            </div>

            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
                Início Vigência
              </label>
              <input
                type="date"
                value={startValidity}
                onChange={(e) => setStartValidity(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
              />
            </div>

            <div>
              <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
                Fim Vigência
              </label>
              <input
                type="date"
                value={endValidity}
                onChange={(e) => setEndValidity(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
              />
            </div>

            <div className="md:col-span-4 flex items-end justify-between gap-3">
              <p className="text-[11px] text-slate-500">
                Para importação em lote (.csv/.xlsx), use colunas:{' '}
                <code>codigo</code>, <code>tabela</code>, <code>descricao</code> e opcionalmente{' '}
                <code>registro_ans</code>, <code>inicio_vigencia</code>, <code>fim_vigencia</code>.
              </p>
              <button
                type="submit"
                disabled={saving}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-brand-700 px-4 py-2 text-xs font-semibold text-white hover:bg-brand-800 disabled:opacity-60"
              >
                <PlusCircle className="h-4 w-4" />
                {saving ? 'Salvando...' : 'Adicionar Código'}
              </button>
            </div>
          </form>
        )}

        {/* Filter Bar */}
        <div className="flex flex-col sm:flex-row gap-3">
          <div className="relative flex-1">
            <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Buscar por código, descrição ou Registro ANS..."
              className="w-full pl-9 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs"
            />
          </div>
          <select
            value={filterTable}
            onChange={(e) => setFilterTable(e.target.value)}
            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
          >
            <option value="">Todas as tabelas</option>
            {TABLE_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                Tabela {opt.value}
              </option>
            ))}
          </select>
        </div>

        {/* Table */}
        {loading ? (
          <p className="py-6 text-center text-xs text-slate-500">Carregando códigos próprios...</p>
        ) : items.length > 0 ? (
          <div className="overflow-x-auto rounded-lg border border-slate-200">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 uppercase text-slate-600">
                <tr>
                  <th className="px-4 py-2.5">Operadora (ANS)</th>
                  <th className="px-4 py-2.5">Tabela</th>
                  <th className="px-4 py-2.5">Código</th>
                  <th className="px-4 py-2.5">Descrição</th>
                  <th className="px-4 py-2.5">Vigência</th>
                  {canEdit && <th className="px-4 py-2.5 text-right">Ação</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {items.map((item) => (
                  <tr key={item.id} className="hover:bg-slate-50">
                    <td className="px-4 py-2.5 font-mono text-slate-700">
                      {item.operator_ans_code || 'Todas (Global)'}
                    </td>
                    <td className="px-4 py-2.5 font-mono font-semibold text-slate-800">
                      {item.table_code}
                    </td>
                    <td className="px-4 py-2.5 font-mono font-bold text-brand-800">
                      {item.code}
                    </td>
                    <td className="px-4 py-2.5 text-slate-700">{item.description}</td>
                    <td className="px-4 py-2.5 text-slate-500">
                      {item.start_validity || 'Livre'} até {item.end_validity || 'Indeterminado'}
                    </td>
                    {canEdit && (
                      <td className="px-4 py-2.5 text-right">
                        <button
                          type="button"
                          onClick={() => void handleDelete(item.id)}
                          className="inline-flex items-center gap-1 text-red-600 hover:text-red-700 font-semibold"
                          title="Remover exceção"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 p-6 text-center text-xs text-slate-500">
            Nenhum código próprio ou exceção cadastrada ainda. Use o formulário acima ou importe uma
            planilha CSV/Excel.
          </div>
        )}
      </div>
    </section>
  );
};
