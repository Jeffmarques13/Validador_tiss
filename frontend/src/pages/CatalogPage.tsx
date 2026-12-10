import React, { useCallback, useEffect, useRef, useState } from 'react';
import { BookOpen, CheckCircle2, Database, DownloadCloud, FileUp, RefreshCw } from 'lucide-react';
import { apiRequest } from '../api/client';
import { CustomCodesManager } from '../components/CustomCodesManager';
import { SpreadsheetSourcesManager } from '../components/SpreadsheetSourcesManager';
import { useAuth } from '../context/AuthContext';

interface TussTable {
  table_code: string;
  table_name: string;
  category: string;
  competence: string;
  records_count: number;
  downloaded_at: string;
  sha256: string | null;
}

interface CatalogStatus {
  active_tuss_tables: TussTable[];
  active_schema_version: string | null;
  local_tuss_package_available: boolean;
}

interface XsdVersion {
  id: string;
  component: string;
  version_code: string;
  competence: string;
  status: string;
  sha256: string | null;
  compile_error: string | null;
}

interface XsdCatalogStatus {
  local_xsd_package_available: boolean;
  versions: XsdVersion[];
}

interface XsdHistory {
  official_source_url: string;
  competences: Array<{
    competence: string;
    competence_label: string;
    communication_versions: string[];
  }>;
}

interface OperatorDirectoryStatus {
  count: number;
  updated_at: string | null;
  official_source_url: string;
}

interface TussImportResult {
  imported: boolean;
  tables: Array<{
    table_code: string;
    table_name: string;
    competence: string;
    records_count: number;
    imported: boolean;
  }>;
}

export const CatalogPage: React.FC = () => {
  const { user } = useAuth();
  const xsdUploadRef = useRef<HTMLInputElement | null>(null);
  const [catalog, setCatalog] = useState<CatalogStatus | null>(null);
  const [xsdCatalog, setXsdCatalog] = useState<XsdCatalogStatus | null>(null);
  const [xsdHistory, setXsdHistory] = useState<XsdHistory | null>(null);
  const [selectedCompetence, setSelectedCompetence] = useState('');
  const [operatorDirectory, setOperatorDirectory] = useState<OperatorDirectoryStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [importing, setImporting] = useState(false);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadCatalog = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [tussResult, xsdResult, operatorResult] = await Promise.all([
        apiRequest<CatalogStatus>('/api/catalog/tuss'),
        apiRequest<XsdCatalogStatus>('/api/catalog/xsd'),
        apiRequest<OperatorDirectoryStatus>('/api/catalog/operators'),
      ]);
      setCatalog(tussResult);
      setXsdCatalog(xsdResult);
      setOperatorDirectory(operatorResult);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao carregar o catálogo TUSS.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadCatalog();
  }, [loadCatalog]);

  const uploadManualXsdZip = async (file: File) => {
    setImporting(true);
    setError(null);
    setMessage(null);
    try {
      const formData = new FormData();
      formData.append('file', file);
      const result = await apiRequest<{
        staged: Array<{ component: string; version_code: string; status: string }>;
      }>('/api/catalog/xsd/upload-zip', {
        method: 'POST',
        body: formData,
      });
      const summary = result.staged
        .map((s) => `${s.component} ${s.version_code} (${s.status})`)
        .join(', ');
      setMessage(`Pacote XSD preparado em staging: ${summary}. Clique em Ativar na tabela abaixo.`);
      await loadCatalog();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao enviar pacote XSD (.zip).');
    } finally {
      setImporting(false);
    }
  };

  const importLatestCatalog = async () => {
    setImporting(true);
    setError(null);
    setMessage(null);
    try {
      const result = await apiRequest<TussImportResult>('/api/catalog/tuss/import-local', {
        method: 'POST',
      });
      const summary = result.tables
        .map((table) =>
          `${table.imported ? 'Importada' : 'Reativada'} a tabela ${table.table_code} — ${table.table_name}, competência ${table.competence} (${table.records_count.toLocaleString('pt-BR')} termos)`
        )
        .join('; ');
      setMessage(
        `${summary}.`
      );
      await loadCatalog();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao importar o catálogo TUSS.');
    } finally {
      setImporting(false);
    }
  };

  const importLatestXsd = async () => {
    setImporting(true);
    setError(null);
    setMessage(null);
    try {
      const result = await apiRequest<{ versions: Array<{ component: string; version_code: string; status: string }> }>(
        '/api/catalog/xsd/import-local',
        { method: 'POST' }
      );
      const summary = result.versions
        .map((version) => `${version.component} ${version.version_code}: ${version.status}`)
        .join('; ');
      setMessage(`Pacote XSD importado para revisão. ${summary}`);
      await loadCatalog();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao importar o pacote XSD.');
    } finally {
      setImporting(false);
    }
  };

  const loadHistoricalVersions = async () => {
    setLoadingHistory(true);
    setError(null);
    try {
      const result = await apiRequest<XsdHistory>('/api/catalog/xsd/history');
      setXsdHistory(result);
      setSelectedCompetence(result.competences[0]?.competence ?? '');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao consultar o histórico oficial da ANS.');
    } finally {
      setLoadingHistory(false);
    }
  };

  const downloadHistoricalVersion = async () => {
    if (!selectedCompetence) return;
    setImporting(true);
    setError(null);
    setMessage(null);
    try {
      const result = await apiRequest<{
        competence: string;
        versions: Array<{ component: string; version_code: string; status: string; compile_error: string | null }>;
      }>(`/api/catalog/xsd/history/${selectedCompetence}/download`, { method: 'POST' });
      const summary = result.versions
        .map((version) => `${version.component} ${version.version_code}: ${version.status}`)
        .join('; ');
      setMessage(`Pacote oficial da competência ${result.competence} baixado e preparado para revisão. ${summary}`);
      await loadCatalog();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao baixar a versão histórica.');
    } finally {
      setImporting(false);
    }
  };

  const refreshOperatorDirectory = async () => {
    setImporting(true);
    setError(null);
    setMessage(null);
    try {
      const result = await apiRequest<OperatorDirectoryStatus>('/api/catalog/operators/refresh', {
        method: 'POST',
      });
      setOperatorDirectory(result);
      setMessage(`Cadastro ANS atualizado: ${result.count.toLocaleString('pt-BR')} operadoras.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao atualizar o cadastro de operadoras.');
    } finally {
      setImporting(false);
    }
  };

  const updateXsdStatus = async (version: XsdVersion, action: 'activate' | 'rollback') => {
    setError(null);
    setMessage(null);
    try {
      const result = await apiRequest<{ status?: string; reactivated_version?: string | null }>(
        `/api/catalog/xsd/${version.id}/${action}`,
        { method: 'POST' }
      );
      setMessage(
        action === 'activate'
          ? `Ativado schema ${version.component} ${version.version_code}.`
          : `Rollback concluído. Versão anterior reativada: ${result.reactivated_version || 'nenhuma'}.`
      );
      await loadCatalog();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao atualizar a versão XSD.');
    }
  };

  return (
    <div className="space-y-6">
      <header>
        <h2 className="text-2xl font-bold text-slate-900">Versões & Tabelas TUSS</h2>
        <p className="mt-1 text-sm text-slate-500">
          Consulte os catálogos oficiais disponíveis e carregue a tabela de procedimentos na validação.
        </p>
      </header>

      {error && <div role="alert" className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">{error}</div>}
      {message && <div role="status" className="rounded-xl border border-brand-200 bg-brand-50 p-4 text-sm text-brand-800">{message}</div>}

      <section className="grid gap-4 sm:grid-cols-2">
        <div className="flex items-start gap-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="rounded-lg bg-brand-50 p-2.5 text-brand-700"><BookOpen className="h-5 w-5" /></div>
          <div>
            <p className="text-xs font-semibold uppercase text-slate-500">Schema XSD ativo</p>
            <p className="mt-1 text-lg font-bold text-slate-900">{catalog?.active_schema_version || 'Nenhum carregado'}</p>
          </div>
        </div>
        <div className="flex items-start gap-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="rounded-lg bg-emerald-50 p-2.5 text-emerald-700"><Database className="h-5 w-5" /></div>
          <div>
            <p className="text-xs font-semibold uppercase text-slate-500">Tabelas TUSS ativas</p>
            <p className="mt-1 text-lg font-bold text-slate-900">{catalog?.active_tuss_tables.length ?? '—'}</p>
          </div>
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h3 className="font-bold text-slate-900">Versões históricas do TISS</h3>
            <p className="mt-1 text-xs text-slate-500">
              Consulte o histórico oficial da ANS e baixe uma competência anterior para compilar e ativar.
              XMLs são associados automaticamente ao schema pela versão declarada no próprio arquivo.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {user?.role === 'ADMIN' && (
              <>
                <input
                  ref={xsdUploadRef}
                  type="file"
                  accept=".zip"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) void uploadManualXsdZip(f);
                    e.target.value = '';
                  }}
                />
                <button
                  type="button"
                  onClick={() => xsdUploadRef.current?.click()}
                  disabled={importing}
                  className="inline-flex items-center justify-center gap-2 rounded-lg border border-brand-200 bg-brand-50 px-3.5 py-2.5 text-sm font-semibold text-brand-800 hover:bg-brand-100 disabled:opacity-50"
                >
                  <FileUp className="h-4 w-4" />
                  Enviar ZIP XSD (3.x / 4.x)
                </button>
              </>
            )}
            <button
              type="button"
              onClick={() => void loadHistoricalVersions()}
              disabled={loadingHistory}
              className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              {loadingHistory ? <RefreshCw className="h-4 w-4 animate-spin" /> : <DownloadCloud className="h-4 w-4" />}
              {loadingHistory ? 'Consultando ANS...' : 'Consultar histórico ANS'}
            </button>
          </div>
        </div>
        {xsdHistory && (
          <div className="mt-4 flex flex-col gap-3 sm:flex-row">
            <label className="min-w-0 flex-1">
              <span className="mb-1 block text-xs font-semibold text-slate-600">Competência histórica</span>
              <select
                value={selectedCompetence}
                onChange={(event) => setSelectedCompetence(event.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-700"
              >
                {xsdHistory.competences.map((entry) => (
                  <option key={entry.competence} value={entry.competence}>
                    {entry.competence_label} — {entry.communication_versions.join(', ') || 'sem versão de Comunicação'}
                  </option>
                ))}
              </select>
            </label>
            {user?.role === 'ADMIN' && (
              <button
                type="button"
                onClick={downloadHistoricalVersion}
                disabled={importing || !selectedCompetence}
                className="mt-auto inline-flex items-center justify-center gap-2 rounded-lg bg-brand-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-brand-800 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {importing ? <RefreshCw className="h-4 w-4 animate-spin" /> : <DownloadCloud className="h-4 w-4" />}
                {importing ? 'Baixando e compilando...' : 'Baixar e preparar'}
              </button>
            )}
          </div>
        )}
      </section>

      <section className="flex flex-col gap-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h3 className="font-bold text-slate-900">Cadastro de operadoras ANS</h3>
          <p className="mt-1 text-xs text-slate-500">
            {operatorDirectory?.count
              ? `${operatorDirectory.count.toLocaleString('pt-BR')} registros disponíveis para identificar as operadoras nos XMLs.`
              : 'Atualize o cadastro oficial para mostrar o nome da operadora pelo registro ANS do XML.'}
            {operatorDirectory?.updated_at && ` Atualizado em ${new Date(operatorDirectory.updated_at).toLocaleString('pt-BR')}.`}
          </p>
        </div>
        {user?.role === 'ADMIN' && (
          <button
            type="button"
            onClick={refreshOperatorDirectory}
            disabled={importing}
            className="inline-flex items-center justify-center gap-2 rounded-lg border border-slate-300 px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            {importing ? <RefreshCw className="h-4 w-4 animate-spin" /> : <RefreshCw className="h-4 w-4" />}
            Atualizar cadastro ANS
          </button>
        )}
      </section>

      <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-col gap-3 border-b border-slate-200 p-5 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h3 className="font-bold text-slate-900">Schemas oficiais TISS</h3>
            <p className="mt-1 text-xs text-slate-500">
              A importação compila os schemas e os deixa em revisão; somente versões compiladas podem ser ativadas.
            </p>
          </div>
          {user?.role === 'ADMIN' && (
            <button
              type="button"
              onClick={importLatestXsd}
              disabled={importing || loading || !xsdCatalog?.local_xsd_package_available}
              className="inline-flex items-center justify-center gap-2 rounded-lg bg-brand-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-brand-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {importing ? <RefreshCw className="h-4 w-4 animate-spin" /> : <DownloadCloud className="h-4 w-4" />}
              {importing ? 'Importando pacote...' : 'Importar pacote local'}
            </button>
          )}
        </div>
        {loading ? (
          <p className="p-8 text-center text-sm text-slate-500">Carregando schemas...</p>
        ) : xsdCatalog?.versions.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-600">
                <tr>
                  <th className="px-5 py-3">Componente</th>
                  <th className="px-5 py-3">Versão</th>
                  <th className="px-5 py-3">Competência</th>
                  <th className="px-5 py-3">Estado</th>
                  <th className="px-5 py-3">Ação</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {xsdCatalog.versions.map((version) => (
                  <tr key={version.id}>
                    <td className="px-5 py-3 font-medium text-slate-800">{version.component}</td>
                    <td className="px-5 py-3 font-mono text-slate-700">{version.version_code}</td>
                    <td className="px-5 py-3 font-mono text-slate-700">{version.competence}</td>
                    <td className="px-5 py-3">
                      <span className={`rounded-full px-2.5 py-1 text-xs font-semibold ${
                        version.status === 'ACTIVE'
                          ? 'bg-emerald-100 text-emerald-800'
                          : version.status === 'FAILED_COMPILATION'
                            ? 'bg-red-100 text-red-800'
                            : 'bg-amber-100 text-amber-800'
                      }`}>
                        {version.status}
                      </span>
                      {version.compile_error && (
                        <p className="mt-1 max-w-md text-xs text-red-700">{version.compile_error}</p>
                      )}
                    </td>
                    <td className="px-5 py-3">
                      {user?.role === 'ADMIN' && version.status === 'STAGING' && (
                        <button
                          type="button"
                          onClick={() => updateXsdStatus(version, 'activate')}
                          className="text-xs font-semibold text-brand-700 hover:underline"
                        >
                          Aprovar e ativar
                        </button>
                      )}
                      {user?.role === 'ADMIN' && version.status === 'ACTIVE' && (
                        <button
                          type="button"
                          onClick={() => updateXsdStatus(version, 'rollback')}
                          className="text-xs font-semibold text-red-700 hover:underline"
                        >
                          Rollback
                        </button>
                      )}
                      {version.status === 'FAILED_COMPILATION' && (
                        <span className="text-xs text-slate-500">Não ativável</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="p-8 text-center text-sm text-slate-500">
            Nenhum schema foi carregado.
            {!xsdCatalog?.local_xsd_package_available && ' O pacote oficial não está presente no catálogo local.'}
          </p>
        )}
      </section>

      <section className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-col gap-3 border-b border-slate-200 p-5 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h3 className="font-bold text-slate-900">Catálogo de tabelas TUSS</h3>
            <p className="mt-1 text-xs text-slate-500">
              Importa as tabelas ANS 19 (materiais/OPME), 20 (medicamentos) e 22 (procedimentos) do pacote local.
            </p>
          </div>
          {user?.role === 'ADMIN' && (
            <button
              type="button"
              onClick={importLatestCatalog}
              disabled={importing || loading || !catalog?.local_tuss_package_available}
              className="inline-flex items-center justify-center gap-2 rounded-lg bg-brand-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-brand-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {importing ? <RefreshCw className="h-4 w-4 animate-spin" /> : <DownloadCloud className="h-4 w-4" />}
              {importing ? 'Importando tabelas 18, 19, 20 e 22...' : 'Importar tabelas do pacote local'}
            </button>
          )}
        </div>

        {loading ? (
          <p className="p-8 text-center text-sm text-slate-500">Carregando catálogos...</p>
        ) : catalog?.active_tuss_tables.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-600">
                <tr>
                  <th className="px-5 py-3">Tabela</th>
                  <th className="px-5 py-3">Categoria</th>
                  <th className="px-5 py-3">Competência</th>
                  <th className="px-5 py-3 text-right">Termos</th>
                  <th className="px-5 py-3">Estado</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {catalog.active_tuss_tables.map((table) => (
                  <tr key={table.table_code}>
                    <td className="px-5 py-3 font-medium text-slate-800">
                      {table.table_code} — {table.table_name}
                    </td>
                    <td className="px-5 py-3 text-slate-600">{table.category}</td>
                    <td className="px-5 py-3 font-mono text-slate-700">{table.competence}</td>
                    <td className="px-5 py-3 text-right">{table.records_count.toLocaleString('pt-BR')}</td>
                    <td className="px-5 py-3">
                      <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-700">
                        <CheckCircle2 className="h-4 w-4" /> Ativa
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="p-8 text-center text-sm text-slate-500">
            <p>Nenhuma tabela TUSS foi carregada.</p>
            {!catalog?.local_tuss_package_available && (
              <p className="mt-1 text-xs">O pacote oficial não está presente no catálogo local do backend.</p>
            )}
          </div>
        )}
      </section>

      <SpreadsheetSourcesManager />

      <CustomCodesManager />
    </div>
  );
};
