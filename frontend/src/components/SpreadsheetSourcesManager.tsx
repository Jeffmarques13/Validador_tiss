import React, { useCallback, useEffect, useState } from 'react';
import {
  CheckCircle2,
  Eye,
  FolderOpen,
  PlusCircle,
  Trash2,
  XCircle,
} from 'lucide-react';
import { apiRequest } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { FolderFileBrowserModal } from './FolderFileBrowserModal';

interface SpreadsheetSourceItem {
  id: string;
  name: string;
  operator_ans_code: string | null;
  default_table_code: string;
  path: string;
  source_kind: string;
  sheet_name: string | null;
  header_row_index: number | null;
  code_column: string | null;
  description_column: string | null;
  table_column: string | null;
  start_date_column: string | null;
  end_date_column: string | null;
  path_available: boolean;
  files_count: number;
}

interface InspectResult {
  source_kind: string;
  resolved_path: string;
  files_found: string[];
  inspected_file: string;
  sheets: string[];
  selected_sheet: string;
  detected_header_row: number;
  columns: string[];
  detected_code_column: string | null;
  detected_description_column: string | null;
  detected_table_column: string | null;
  detected_start_date_column: string | null;
  detected_end_date_column: string | null;
  sample_rows: string[][];
}

const DEFAULT_TABLE_OPTIONS = [
  { value: '*', label: 'Qualquer tabela do XML (*)' },
  { value: '00', label: '00 — Tabela Própria das Operadoras' },
  { value: '18', label: '18 — Diárias, Taxas e Gases' },
  { value: '19', label: '19 — Materiais e OPME' },
  { value: '20', label: '20 — Medicamentos' },
  { value: '22', label: '22 — Procedimentos e Eventos' },
  { value: '98', label: '98 — Tabela Própria de Pacotes' },
];

export const SpreadsheetSourcesManager: React.FC = () => {
  const { user } = useAuth();
  const canEdit = user && ['ADMIN', 'AUDITOR', 'FATURISTA'].includes(user.role);

  const [sources, setSources] = useState<SpreadsheetSourceItem[]>([]);
  const [loading, setLoading] = useState(true);

  const [name, setName] = useState('');
  const [operatorAns, setOperatorAns] = useState('');
  const [defaultTable, setDefaultTable] = useState('*');
  const [pathInput, setPathInput] = useState('');
  const [browserOpen, setBrowserOpen] = useState(false);

  const [inspecting, setInspecting] = useState(false);
  const [preview, setPreview] = useState<InspectResult | null>(null);
  const [sheetName, setSheetName] = useState('');
  const [headerRow, setHeaderRow] = useState<number | ''>('');
  const [codeCol, setCodeCol] = useState('');
  const [descCol, setDescCol] = useState('');
  const [tableCol, setTableCol] = useState('');
  const [startCol, setStartCol] = useState('');
  const [endCol, setEndCol] = useState('');

  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadSources = useCallback(async () => {
    setLoading(true);
    try {
      const rows = await apiRequest<SpreadsheetSourceItem[]>('/api/catalog/custom-codes/sources');
      setSources(rows);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao listar direcionamentos.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSources();
  }, [loadSources]);

  const runInspect = async (overrides?: {
    pathOverride?: string;
    sheet?: string;
    header?: number | '';
    sampleFile?: string;
  }) => {
    const targetPath = (overrides?.pathOverride ?? pathInput).trim();
    if (!targetPath) {
      setError('Informe o caminho completo da pasta ou arquivo Excel/CSV.');
      return;
    }
    setInspecting(true);
    setError(null);
    setFeedback(null);
    try {
      const targetSheet = overrides?.sheet !== undefined ? overrides.sheet : sheetName;
      const targetHeader = overrides?.header !== undefined ? overrides.header : headerRow;
      const res = await apiRequest<InspectResult>('/api/catalog/custom-codes/sources/inspect', {
        method: 'POST',
        body: JSON.stringify({
          path: targetPath,
          sample_file_name: overrides?.sampleFile || undefined,
          sheet_name: targetSheet || undefined,
          header_row_index: targetHeader ? Number(targetHeader) : undefined,
        }),
      });
      setPreview(res);
      setSheetName(res.selected_sheet);
      setHeaderRow(res.detected_header_row);
      setCodeCol(res.detected_code_column || '');
      setDescCol(res.detected_description_column || '');
      setTableCol(res.detected_table_column || '');
      setStartCol(res.detected_start_date_column || '');
      setEndCol(res.detected_end_date_column || '');
      if (!name.trim()) {
        setName(`Tabela ${res.inspected_file}`);
      }
    } catch (err) {
      setPreview(null);
      setError(err instanceof Error ? err.message : 'Falha ao analisar a planilha/pasta.');
    } finally {
      setInspecting(false);
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setFeedback(null);
    try {
      await apiRequest<SpreadsheetSourceItem>('/api/catalog/custom-codes/sources', {
        method: 'POST',
        body: JSON.stringify({
          name: name.trim() || `Fonte ${operatorAns || 'Global'}`,
          operator_ans_code: operatorAns.trim() || null,
          default_table_code: defaultTable,
          path: pathInput.trim(),
          sheet_name: sheetName.trim() || null,
          header_row_index: headerRow ? Number(headerRow) : null,
          code_column: codeCol.trim() || null,
          description_column: descCol.trim() || null,
          table_column: tableCol.trim() || null,
          start_date_column: startCol.trim() || null,
          end_date_column: endCol.trim() || null,
        }),
      });
      setFeedback(
        'Direcionamento salvo! O validador passará a consultar esta pasta/planilha diretamente na validação de XML (sem precisar importar para o banco).'
      );
      setName('');
      setPathInput('');
      setPreview(null);
      setSheetName('');
      setHeaderRow('');
      setCodeCol('');
      setDescCol('');
      setTableCol('');
      setStartCol('');
      setEndCol('');
      await loadSources();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao salvar direcionamento.');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (id: string) => {
    setError(null);
    setFeedback(null);
    try {
      await apiRequest(`/api/catalog/custom-codes/sources/${id}`, { method: 'DELETE' });
      setFeedback('Direcionamento removido.');
      await loadSources();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao remover direcionamento.');
    }
  };

  return (
    <section className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
      <div className="border-b border-slate-200 px-5 py-4">
        <div className="flex items-center gap-2">
          <FolderOpen className="h-5 w-5 text-brand-700" />
          <h3 className="text-base font-bold text-slate-900">
            Direcionamento de Pastas e Planilhas por Operadora (Leitura Direta)
          </h3>
        </div>
        <p className="text-xs text-slate-500 mt-1">
          Configure o caminho de uma pasta ou arquivo (<code>.xlsx</code>,{' '}
          <code>.xls</code> antigo, <code>.csv</code> ou <code>.pdf</code>) diretamente no computador ou rede. O
          validador detecta o layout automaticamente (mesmo com cabeçalho após a linha 1 ou tabelas em PDF) e consulta
          o arquivo sob demanda na hora de validar o XML — sem precisar formatar nem importar para o
          banco.
        </p>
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
            onSubmit={handleSave}
            className="space-y-4 rounded-xl border border-slate-200 bg-slate-50/70 p-4"
          >
            <div className="grid grid-cols-1 md:grid-cols-6 gap-3">
              <div className="md:col-span-2">
                <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
                  Nome da Fonte *
                </label>
                <input
                  type="text"
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Ex: Tabela Própria CABESP"
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
                />
              </div>

              <div>
                <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
                  Registro ANS (Opcional)
                </label>
                <input
                  type="text"
                  value={operatorAns}
                  onChange={(e) => setOperatorAns(e.target.value)}
                  placeholder="Vazio = Todas"
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-mono"
                />
              </div>

              <div className="md:col-span-3">
                <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
                  Tabela Padrão (quando planilha não tiver coluna Tabela)
                </label>
                <select
                  value={defaultTable}
                  onChange={(e) => setDefaultTable(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
                >
                  {DEFAULT_TABLE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="md:col-span-4">
                <label className="block text-[11px] font-semibold uppercase text-slate-600 mb-1">
                  Caminho da Pasta ou Arquivo Excel / CSV no Computador ou Rede *
                </label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    required
                    value={pathInput}
                    onChange={(e) => setPathInput(e.target.value)}
                    placeholder="Clique em Procurar ou cole o caminho (ex: C:\Tabelas_Operadoras\CABESP)"
                    className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-mono"
                  />
                  <button
                    type="button"
                    onClick={() => setBrowserOpen(true)}
                    className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 px-3 py-1.5 text-xs font-semibold text-slate-700 shadow-sm"
                  >
                    <FolderOpen className="h-4 w-4 text-brand-700" />
                    Procurar...
                  </button>
                </div>
              </div>

              <div className="md:col-span-2 flex items-end gap-2">
                <button
                  type="button"
                  disabled={inspecting || !pathInput.trim()}
                  onClick={() => void runInspect({ sheet: '', header: '' })}
                  className="flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg border border-brand-200 bg-brand-50 px-3 py-2 text-xs font-semibold text-brand-800 hover:bg-brand-100 disabled:opacity-50"
                >
                  <Eye className="h-4 w-4" />
                  {inspecting ? 'Analisando...' : 'Detectar Layout'}
                </button>
                <button
                  type="submit"
                  disabled={saving || !pathInput.trim()}
                  className="inline-flex items-center justify-center gap-1.5 rounded-lg bg-brand-700 px-4 py-2 text-xs font-semibold text-white hover:bg-brand-800 disabled:opacity-50"
                >
                  <PlusCircle className="h-4 w-4" />
                  {saving ? 'Salvando...' : 'Salvar'}
                </button>
              </div>
            </div>

            {/* Auto-Detected Layout Preview & Fine-Tuning */}
            {preview && (
              <div className="rounded-xl border border-brand-200 bg-white p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <span className="font-bold text-brand-900">
                    Layout Detectado — {preview.source_kind === 'FOLDER' ? `Pasta (${preview.files_found.length} arquivo(s))` : 'Arquivo Único'}:{' '}
                    <span className="font-mono">{preview.inspected_file}</span>
                  </span>
                  <span className="text-slate-500">
                    Ajuste abaixo apenas se quiser sobrescrever a detecção automática:
                  </span>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-2.5">
                  <div>
                    <label className="block text-[10px] font-semibold uppercase text-slate-600 mb-1">
                      Aba (Sheet)
                    </label>
                    <select
                      value={sheetName}
                      onChange={(e) => {
                        setSheetName(e.target.value);
                        void runInspect({ sheet: e.target.value, header: '' });
                      }}
                      className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                    >
                      <option value="">Todas as abas (Auto)</option>
                      {preview.sheets.map((s) => (
                        <option key={s} value={s}>
                          {s}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="block text-[10px] font-semibold uppercase text-slate-600 mb-1">
                      Linha Cabeçalho
                    </label>
                    <div className="flex gap-1">
                      <input
                        type="number"
                        min={1}
                        max={200}
                        value={headerRow}
                        onChange={(e) => setHeaderRow(e.target.value ? Number(e.target.value) : '')}
                        className="w-full rounded border border-slate-300 px-2 py-1 text-xs"
                      />
                      <button
                        type="button"
                        onClick={() => void runInspect()}
                        className="px-2 py-1 rounded bg-slate-100 hover:bg-slate-200 text-[10px] font-semibold text-slate-700"
                      >
                        Aplicar
                      </button>
                    </div>
                  </div>

                  <div>
                    <label className="block text-[10px] font-semibold uppercase text-brand-800 mb-1">
                      Coluna Código *
                    </label>
                    <select
                      value={codeCol}
                      onChange={(e) => setCodeCol(e.target.value)}
                      className="w-full rounded border border-brand-300 bg-brand-50/40 px-2 py-1 text-xs font-semibold"
                    >
                      <option value="">Automático</option>
                      {preview.columns.map((c, idx) => (
                        <option key={`${c}-${idx}`} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="block text-[10px] font-semibold uppercase text-slate-600 mb-1">
                      Coluna Descrição
                    </label>
                    <select
                      value={descCol}
                      onChange={(e) => setDescCol(e.target.value)}
                      className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                    >
                      <option value="">Automático</option>
                      {preview.columns.map((c, idx) => (
                        <option key={`${c}-${idx}`} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="block text-[10px] font-semibold uppercase text-slate-600 mb-1">
                      Coluna Tabela
                    </label>
                    <select
                      value={tableCol}
                      onChange={(e) => setTableCol(e.target.value)}
                      className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                    >
                      <option value="">Usar Tabela Padrão</option>
                      {preview.columns.map((c, idx) => (
                        <option key={`${c}-${idx}`} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="block text-[10px] font-semibold uppercase text-slate-600 mb-1">
                      Vigência (Início)
                    </label>
                    <select
                      value={startCol}
                      onChange={(e) => setStartCol(e.target.value)}
                      className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                    >
                      <option value="">Sem data</option>
                      {preview.columns.map((c, idx) => (
                        <option key={`${c}-${idx}`} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                {/* Sample rows preview */}
                {preview.sample_rows.length > 0 && (
                  <div className="overflow-x-auto rounded border border-slate-200 max-h-48">
                    <table className="w-full text-left text-[11px] border-collapse">
                      <thead className="bg-slate-100 text-slate-700 sticky top-0">
                        <tr>
                          {preview.columns.map((c, idx) => (
                            <th
                              key={`${c}-${idx}`}
                              className={`px-2.5 py-1.5 border-b border-slate-200 whitespace-nowrap ${
                                c === codeCol ? 'bg-brand-100 text-brand-900 font-bold' : ''
                              }`}
                            >
                              {c}
                            </th>
                          ))}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {preview.sample_rows.map((row, rIdx) => (
                          <tr key={rIdx} className="hover:bg-slate-50">
                            {row.map((cell, cIdx) => (
                              <td
                                key={cIdx}
                                className={`px-2.5 py-1 whitespace-nowrap max-w-[220px] truncate ${
                                  preview.columns[cIdx] === codeCol
                                    ? 'font-mono font-bold text-brand-800 bg-brand-50/40'
                                    : 'text-slate-600'
                                }`}
                              >
                                {cell || '—'}
                              </td>
                            ))}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}
          </form>
        )}

        {/* Active Direct Sources List */}
        {loading ? (
          <p className="py-4 text-center text-xs text-slate-500">Carregando direcionamentos...</p>
        ) : sources.length > 0 ? (
          <div className="overflow-x-auto rounded-lg border border-slate-200">
            <table className="w-full text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 uppercase text-slate-600">
                <tr>
                  <th className="px-4 py-2.5">Fonte / Operadora</th>
                  <th className="px-4 py-2.5">Caminho Configurado</th>
                  <th className="px-4 py-2.5">Tabela / Coluna Código</th>
                  <th className="px-4 py-2.5">Status em Disco</th>
                  {canEdit && <th className="px-4 py-2.5 text-right">Ação</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {sources.map((src) => (
                  <tr key={src.id} className="hover:bg-slate-50">
                    <td className="px-4 py-2.5">
                      <span className="font-semibold text-slate-900 block">{src.name}</span>
                      <span className="font-mono text-[11px] text-slate-500">
                        ANS: {src.operator_ans_code || 'Todas (Global)'}
                      </span>
                    </td>
                    <td className="px-4 py-2.5 font-mono text-[11px] text-slate-700 break-all max-w-md">
                      {src.path}
                    </td>
                    <td className="px-4 py-2.5 text-slate-600">
                      <span className="block">
                        Tabela: <strong>{src.default_table_code}</strong>
                      </span>
                      <span className="text-[11px] text-slate-500">
                        Cód: {src.code_column || 'Auto'} • Aba: {src.sheet_name || 'Todas'}
                      </span>
                    </td>
                    <td className="px-4 py-2.5">
                      {src.path_available ? (
                        <span className="inline-flex items-center gap-1 text-emerald-700 font-semibold">
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          Acessível ({src.files_count} arq.)
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 text-red-700 font-semibold">
                          <XCircle className="w-3.5 h-3.5" />
                          Caminho não encontrado
                        </span>
                      )}
                    </td>
                    {canEdit && (
                      <td className="px-4 py-2.5 text-right">
                        <button
                          type="button"
                          onClick={() => void handleDelete(src.id)}
                          className="text-red-600 hover:text-red-700"
                          title="Remover direcionamento"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="rounded-lg border border-dashed border-slate-200 bg-slate-50 p-5 text-center text-xs text-slate-500">
            Nenhuma pasta ou planilha Excel direcionada ainda. Informe o caminho acima e clique em{' '}
            <strong>Detectar Layout</strong>.
          </div>
        )}
      </div>

      <FolderFileBrowserModal
        open={browserOpen}
        initialPath={pathInput}
        onClose={() => setBrowserOpen(false)}
        onSelect={(chosenPath) => {
          setPathInput(chosenPath);
          void runInspect({ pathOverride: chosenPath, sheet: '', header: '' });
        }}
      />
    </section>
  );
};
