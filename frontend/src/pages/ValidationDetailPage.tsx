import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Code2,
  Download,
  FileSpreadsheet,
  FileText,
  Info,
  RefreshCw,
  Search,
  XCircle,
} from 'lucide-react';
import { apiDownloadBlob, apiRequest } from '../api/client';
import { CodeDivergenceReviewTab } from '../components/CodeDivergenceReviewTab';
import type { ValidationFinding, ValidationJobDetail } from '../types';

interface XmlViewData {
  job_id: string;
  original_filename: string;
  encoding: string;
  total_lines: number;
  xml_text: string;
  is_suggested_copy: boolean;
}

function formatBRL(val: string | number | null | undefined): string {
  if (val === null || val === undefined) return 'Não aplicável';
  const num = Number(val);
  if (!Number.isFinite(num)) return String(val);
  return new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(num);
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export const ValidationDetailPage: React.FC<{ exportsEnabled?: boolean }> = ({
  exportsEnabled = false,
}) => {
  const { jobId } = useParams<{ jobId: string }>();
  const [job, setJob] = useState<ValidationJobDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [revalidating, setRevalidating] = useState(false);
  const [revalidateMsg, setRevalidateMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [activeTab, setActiveTab] = useState<'findings' | 'review' | 'guides' | 'xml'>('findings');
  const [severityFilter, setSeverityFilter] = useState<string>('ALL');
  const [searchTerm, setSearchTerm] = useState<string>('');

  const [xmlData, setXmlData] = useState<XmlViewData | null>(null);
  const [xmlLoading, setXmlLoading] = useState(false);
  const [viewingSuggested, setViewingSuggested] = useState(false);
  const [highlightedLine, setHighlightedLine] = useState<number | null>(null);

  const loadDetail = useCallback(async () => {
    if (!jobId) return;
    setLoading(true);
    setError(null);
    try {
      const detail = await apiRequest<ValidationJobDetail>(`/api/validations/${jobId}`);
      setJob(detail);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao carregar validação.');
    } finally {
      setLoading(false);
    }
  }, [jobId]);

  useEffect(() => {
    loadDetail();
  }, [loadDetail]);

  const handleRevalidate = async () => {
    if (!jobId) return;
    setRevalidating(true);
    setRevalidateMsg(null);
    setError(null);
    try {
      const updated = await apiRequest<ValidationJobDetail>(
        `/api/validations/${jobId}/revalidate`,
        { method: 'POST' }
      );
      setJob(updated);
      setRevalidateMsg(
        `XML revalidado com os catálogos atuais (XSD: ${updated.schema_version_used || 'N/A'} | TUSS: ${updated.tuss_competence_used || 'N/A'}).`
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao revalidar o XML.');
    } finally {
      setRevalidating(false);
    }
  };

  const loadXml = useCallback(
    async (suggested = false) => {
      if (!jobId) return;
      setXmlLoading(true);
      try {
        const res = await apiRequest<XmlViewData>(
          `/api/validations/${jobId}/xml?suggested=${suggested ? 'true' : 'false'}`
        );
        setXmlData(res);
        setViewingSuggested(suggested);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Não foi possível carregar o XML.');
      } finally {
        setXmlLoading(false);
      }
    },
    [jobId]
  );

  const jumpToXmlLine = async (line: number) => {
    setHighlightedLine(line);
    setActiveTab('xml');
    if (!xmlData || viewingSuggested) {
      await loadXml(false);
    }
    setTimeout(() => {
      const el = document.getElementById(`xml-line-${line}`);
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
    }, 100);
  };

  const filteredFindings = useMemo(() => {
    if (!job) return [];
    return job.findings.filter((f) => {
      if (severityFilter !== 'ALL' && f.severity !== severityFilter) return false;
      if (searchTerm.trim()) {
        const q = searchTerm.toLowerCase();
        const hay = `${f.code} ${f.category} ${f.description} ${f.guide_number || ''} ${
          f.field_name || ''
        } ${f.rule_violated}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [job, severityFilter, searchTerm]);

  if (loading) {
    return (
      <div className="p-12 text-center text-sm text-slate-600">
        Carregando relatório detalhado da validação...
      </div>
    );
  }

  if (error || !job) {
    return (
      <div className="space-y-4">
        <Link
          to="/importar"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-brand-700 hover:underline"
        >
          <ArrowLeft className="w-4 h-4" /> Voltar para Importação
        </Link>
        <div className="p-5 rounded-xl bg-red-50 border border-red-200 text-red-800 text-sm">
          {error || 'Registro não encontrado.'}
        </div>
      </div>
    );
  }

  const bannerConfig =
    job.status === 'APROVADO'
      ? {
          bg: 'bg-brand-50 border-brand-200',
          text: 'text-brand-900',
          badge: 'bg-brand-600 text-white',
          label: 'STATUS: ARQUIVO APROVADO',
          icon: <CheckCircle2 className="w-6 h-6 text-brand-600" />,
        }
      : job.status === 'APROVADO_COM_ALERTAS'
      ? {
          bg: 'bg-amber-50 border-amber-200',
          text: 'text-amber-950',
          badge: 'bg-amber-600 text-white',
          label: 'STATUS: APROVADO COM ALERTAS',
          icon: <AlertTriangle className="w-6 h-6 text-amber-600" />,
        }
      : {
          bg: 'bg-red-50 border-red-200',
          text: 'text-red-950',
          badge: 'bg-red-600 text-white',
          label: 'STATUS: ARQUIVO COM INCONSISTÊNCIAS (REPROVADO)',
          icon: <XCircle className="w-6 h-6 text-red-600" />,
        };

  const renderFindingBadge = (f: ValidationFinding) => {
    switch (f.severity) {
      case 'ERRO_CRITICO':
        return (
          <span className="px-2.5 py-0.5 rounded text-xs font-bold bg-red-100 text-red-800 border border-red-200">
            ERRO CRÍTICO
          </span>
        );
      case 'ERRO_ESTRUTURAL':
        return (
          <span className="px-2.5 py-0.5 rounded text-xs font-bold bg-rose-100 text-rose-800 border border-rose-200">
            ERRO ESTRUTURAL
          </span>
        );
      case 'ALERTA':
        return (
          <span className="px-2.5 py-0.5 rounded text-xs font-bold bg-amber-100 text-amber-800 border border-amber-200">
            ALERTA
          </span>
        );
      default:
        return (
          <span className="px-2.5 py-0.5 rounded text-xs font-bold bg-slate-100 text-slate-700 border border-slate-200">
            INFORMAÇÃO
          </span>
        );
    }
  };

  return (
    <div className="space-y-6">
      {/* Top Navigation & Actions */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <Link
          to="/importar"
          className="inline-flex items-center gap-1.5 text-sm font-semibold text-slate-600 hover:text-brand-700"
        >
          <ArrowLeft className="w-4 h-4" />
          Voltar para Importação XML
        </Link>

        <div className="flex flex-wrap items-center gap-2">
          {!job.is_purged && (
            <button
              type="button"
              disabled={revalidating}
              onClick={handleRevalidate}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-brand-200 bg-brand-50 hover:bg-brand-100 disabled:opacity-60 text-brand-800 text-xs font-semibold shadow-sm"
              title="Reexecutar a validação com os catálogos XSD, TUSS e Códigos Próprios atuais"
            >
              <RefreshCw className={`w-4 h-4 ${revalidating ? 'animate-spin' : ''}`} />
              {revalidating ? 'Revalidando...' : 'Revalidar XML'}
            </button>
          )}

          {!job.is_purged && (
            <button
              type="button"
              onClick={() =>
                apiDownloadBlob(
                  `/api/validations/${job.id}/download-original`,
                  job.original_filename
                )
              }
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-xs font-semibold shadow-sm"
            >
              <Download className="w-4 h-4 text-brand-600" />
              Baixar XML Original
            </button>
          )}

          {job.has_suggested_copy && (
            <button
              type="button"
              onClick={() =>
                apiDownloadBlob(
                  `/api/validations/${job.id}/download-original?suggested=true`,
                  `sugestao_${job.original_filename}`
                )
              }
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-brand-200 bg-brand-50 hover:bg-brand-100 text-brand-800 text-xs font-semibold shadow-sm"
            >
              <Download className="w-4 h-4" />
              Baixar Cópia com Sugestões
            </button>
          )}

          {exportsEnabled && (
            <>
              <button
                type="button"
                onClick={() =>
                  apiDownloadBlob(
                    `/api/reports/job/${job.id}?format=pdf`,
                    `relatorio_${job.id}.pdf`
                  )
                }
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold shadow-sm"
              >
                <FileText className="w-4 h-4" /> PDF
              </button>
              <button
                type="button"
                onClick={() =>
                  apiDownloadBlob(
                    `/api/reports/job/${job.id}?format=xlsx`,
                    `relatorio_${job.id}.xlsx`
                  )
                }
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-semibold shadow-sm"
              >
                <FileSpreadsheet className="w-4 h-4" /> Excel
              </button>
              <button
                type="button"
                onClick={() =>
                  apiDownloadBlob(
                    `/api/reports/job/${job.id}?format=csv`,
                    `relatorio_${job.id}.csv`
                  )
                }
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-900 text-white text-xs font-semibold shadow-sm"
              >
                CSV
              </button>
            </>
          )}
        </div>
      </div>

      {/* Revalidation feedback */}
      {revalidateMsg && (
        <div className="p-3.5 rounded-xl bg-brand-50 border border-brand-200 text-brand-800 text-xs font-medium flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 text-brand-600 shrink-0" />
          <span>{revalidateMsg}</span>
        </div>
      )}

      {/* Status Classification Banner */}
      <div className={`rounded-2xl border p-5 ${bannerConfig.bg}`}>
        <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
          <div className="flex items-start gap-3.5">
            <div className="mt-0.5">{bannerConfig.icon}</div>
            <div>
              <span
                className={`inline-block px-2.5 py-0.5 rounded text-xs font-bold tracking-wide ${bannerConfig.badge}`}
              >
                {bannerConfig.label}
              </span>
              <h2 className={`text-lg font-bold mt-1.5 ${bannerConfig.text}`}>
                {job.original_filename}
              </h2>
              <p className="text-xs text-slate-600 mt-0.5">
                SHA-256: <span className="font-mono">{job.file_sha256}</span> • Tamanho:{' '}
                {formatBytes(job.file_size_bytes)} • Codificação: {job.encoding_detected}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-3 text-xs font-semibold">
            <div className="px-3 py-2 rounded-lg bg-white/90 border border-slate-200 text-center">
              <span className="block text-red-700 text-base font-bold">
                {job.critical_errors_count + job.structural_errors_count}
              </span>
              <span className="text-slate-600">Erros</span>
            </div>
            <div className="px-3 py-2 rounded-lg bg-white/90 border border-slate-200 text-center">
              <span className="block text-amber-700 text-base font-bold">{job.warnings_count}</span>
              <span className="text-slate-600">Alertas</span>
            </div>
            <div className="px-3 py-2 rounded-lg bg-white/90 border border-slate-200 text-center">
              <span className="block text-slate-700 text-base font-bold">{job.infos_count}</span>
              <span className="text-slate-600">Info</span>
            </div>
          </div>
        </div>

        {/* Mandatory Normative Disclaimer */}
        <div className="mt-4 pt-3 border-t border-slate-300/60 flex items-start gap-2 text-xs text-slate-700">
          <Info className="w-4 h-4 shrink-0 mt-0.5 text-slate-600" />
          <span>
            <strong>Nota Técnica Normativa:</strong> A aprovação neste validador representa
            conformidade técnica com os schemas XSD, tabelas TUSS e regras implementadas da ANS,
            não constituindo garantia automática de aceitação contratual ou pagamento pela
            operadora.
          </span>
        </div>
      </div>

      {/* Metadata Summary Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-6 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <span className="text-xs font-semibold text-slate-500 uppercase">Operadora</span>
          <p className="text-sm font-bold text-slate-900 mt-1 truncate" title={job.operator_name || undefined}>
            {job.operator_name ||
              (job.operator_registration_number
                ? `Registro ANS ${job.operator_registration_number}`
                : 'Não identificada')}
          </p>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <span className="text-xs font-semibold text-slate-500 uppercase">Versão Identificada</span>
          <p className="text-base font-bold text-slate-900 mt-1">
            {job.detected_tiss_version ? `TISS ${job.detected_tiss_version}` : 'Não identificada'}
          </p>
          <span className="text-xs text-slate-500 block truncate">
            Schema: {job.schema_version_used || 'N/A'}
          </span>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <span className="text-xs font-semibold text-slate-500 uppercase">Tipo de Mensagem</span>
          <p className="text-sm font-bold text-slate-900 mt-1">{job.message_type}</p>
          <span className="text-xs text-slate-500 block truncate">
            {job.guide_type || 'Sem guias assistenciais'}
          </span>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <span className="text-xs font-semibold text-slate-500 uppercase">Lote & Quantidade</span>
          <p className="text-base font-bold text-slate-900 mt-1">{job.guides_count} guia(s)</p>
          <span className="text-xs text-slate-500 block">
            Lote: {job.lot_number || 'Não aplicável'}
          </span>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <span className="text-xs font-semibold text-slate-500 uppercase">Valor Informado</span>
          <p className="text-base font-bold text-slate-900 mt-1">
            {formatBRL(job.informed_total_value)}
          </p>
          <span className="text-xs text-slate-500 block">Declarado no XML</span>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <span className="text-xs font-semibold text-slate-500 uppercase">Valor Calculado</span>
          <p
            className={`text-base font-bold mt-1 ${
              job.informed_total_value !== null &&
              job.calculated_total_value !== null &&
              Number(job.informed_total_value) !== Number(job.calculated_total_value)
                ? 'text-red-700'
                : 'text-brand-700'
            }`}
          >
            {formatBRL(job.calculated_total_value)}
          </p>
          <span className="text-xs text-slate-500 block">Conferência aritmética Decimal</span>
        </div>
      </div>

      {/* Tabs */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="border-b border-slate-200 px-5 flex flex-wrap gap-6 bg-slate-50/60">
          <button
            type="button"
            onClick={() => setActiveTab('findings')}
            className={`py-3.5 text-sm font-semibold border-b-2 transition-colors ${
              activeTab === 'findings'
                ? 'border-brand-600 text-brand-700'
                : 'border-transparent text-slate-600 hover:text-slate-900'
            }`}
          >
            Críticas Encontradas ({job.findings.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('review')}
            className={`py-3.5 text-sm font-semibold border-b-2 transition-colors ${
              activeTab === 'review'
                ? 'border-brand-600 text-brand-700'
                : 'border-transparent text-slate-600 hover:text-slate-900'
            }`}
          >
            Revisão Código × Descrição & E-mail ERP
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('guides')}
            className={`py-3.5 text-sm font-semibold border-b-2 transition-colors ${
              activeTab === 'guides'
                ? 'border-brand-600 text-brand-700'
                : 'border-transparent text-slate-600 hover:text-slate-900'
            }`}
          >
            Conferência por Guia ({job.guides.length})
          </button>
          <button
            type="button"
            onClick={() => {
              setActiveTab('xml');
              if (!xmlData && !job.is_purged) loadXml(false);
            }}
            className={`py-3.5 text-sm font-semibold border-b-2 transition-colors inline-flex items-center gap-1.5 ${
              activeTab === 'xml'
                ? 'border-brand-600 text-brand-700'
                : 'border-transparent text-slate-600 hover:text-slate-900'
            }`}
          >
            <Code2 className="w-4 h-4" />
            Visualizar XML Original
          </button>
        </div>

        {/* Tab 1: Findings */}
        {activeTab === 'findings' && (
          <div className="p-5 space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="flex flex-wrap gap-1.5">
                {[
                  { key: 'ALL', label: 'Todas' },
                  { key: 'ERRO_CRITICO', label: 'Erros Críticos' },
                  { key: 'ERRO_ESTRUTURAL', label: 'Erros Estruturais' },
                  { key: 'ALERTA', label: 'Alertas' },
                  { key: 'INFORMACAO', label: 'Informações' },
                ].map((opt) => (
                  <button
                    key={opt.key}
                    type="button"
                    onClick={() => setSeverityFilter(opt.key)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors ${
                      severityFilter === opt.key
                        ? 'bg-brand-600 text-white'
                        : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>

              <div className="relative w-full sm:w-72">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
                <input
                  type="text"
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  placeholder="Filtrar por guia, código, campo..."
                  className="w-full pl-9 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs focus:outline-none focus:ring-2 focus:ring-brand-600"
                />
              </div>
            </div>

            <div className="space-y-3">
              {filteredFindings.map((f) => (
                <div
                  key={f.id}
                  className="rounded-xl border border-slate-200 p-4 hover:border-slate-300 transition-colors bg-white"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                    <div className="flex flex-wrap items-center gap-2">
                      {renderFindingBadge(f)}
                      <span className="font-mono text-xs font-bold text-slate-800 bg-slate-100 px-2 py-0.5 rounded">
                        {f.code}
                      </span>
                      <span className="text-xs font-semibold text-slate-600 uppercase">
                        Categoria: {f.category}
                      </span>
                      {f.guide_number && (
                        <span className="text-xs font-semibold text-brand-800 bg-brand-50 px-2 py-0.5 rounded border border-brand-200">
                          Guia nº {f.guide_number}
                        </span>
                      )}
                    </div>

                    {f.xml_line && !job.is_purged && (
                      <button
                        type="button"
                        onClick={() => jumpToXmlLine(f.xml_line!)}
                        className="text-xs font-mono font-semibold text-brand-700 hover:underline"
                      >
                        Linha {f.xml_line}
                        {f.xml_column ? `, Col ${f.xml_column}` : ''} (ver no XML →)
                      </button>
                    )}
                  </div>

                  <p className="text-sm font-bold text-slate-900">{f.description}</p>

                  <div className="mt-3 grid grid-cols-1 md:grid-cols-2 gap-3 text-xs bg-slate-50 p-3 rounded-lg border border-slate-100">
                    <div>
                      <span className="font-semibold text-slate-700 block">Regra Violada:</span>
                      <span className="text-slate-600">{f.rule_violated}</span>
                    </div>
                    {f.field_name && (
                      <div>
                        <span className="font-semibold text-slate-700 block">
                          Campo / Caminho XML:
                        </span>
                        <span className="font-mono text-slate-600 break-all">
                          {f.field_name}
                          {f.xpath ? ` (${f.xpath})` : ''}
                        </span>
                      </div>
                    )}
                    <div>
                      <span className="font-semibold text-slate-700 block">
                        Explicação do Problema:
                      </span>
                      <span className="text-slate-600">{f.explanation}</span>
                    </div>
                    <div>
                      <span className="font-semibold text-brand-800 block">
                        Sugestão de Correção:
                      </span>
                      <span className="text-slate-700">{f.suggested_fix}</span>
                    </div>
                    <div className="md:col-span-2 pt-1.5 border-t border-slate-200/70">
                      <span className="font-semibold text-slate-700">Referência Normativa: </span>
                      <span className="text-slate-600">{f.normative_reference}</span>
                    </div>
                  </div>
                </div>
              ))}

              {filteredFindings.length === 0 && (
                <div className="p-8 text-center text-sm text-slate-500">
                  Nenhuma crítica corresponde aos filtros selecionados.
                </div>
              )}
            </div>
          </div>
        )}

        {/* Tab 1.5: Code x Description Divergence Review */}
        {activeTab === 'review' && (
          <CodeDivergenceReviewTab
            jobId={job.id}
            onJumpToLine={(line) => void jumpToXmlLine(line)}
            onCopyGenerated={() => void loadDetail()}
          />
        )}

        {/* Tab 2: Guides Table */}
        {activeTab === 'guides' && (
          <div className="overflow-x-auto">
            {job.guides.length > 0 ? (
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="bg-slate-50 uppercase text-slate-600 border-b border-slate-200">
                    <th className="py-3 px-4">Nº Guia</th>
                    <th className="py-3 px-4">Modalidade</th>
                    <th className="py-3 px-4">Beneficiário (LGPD)</th>
                    <th className="py-3 px-4">Data Exec.</th>
                    <th className="py-3 px-4 text-right">Itens</th>
                    <th className="py-3 px-4 text-right">Procedimentos</th>
                    <th className="py-3 px-4 text-right">Outras Despesas</th>
                    <th className="py-3 px-4 text-right">Total Informado</th>
                    <th className="py-3 px-4 text-right">Total Calculado</th>
                    <th className="py-3 px-4">Conferência</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {job.guides.map((g) => {
                    const otherSum =
                      Number(g.informed_dailies_value) +
                      Number(g.informed_fees_value) +
                      Number(g.informed_materials_value) +
                      Number(g.informed_medications_value) +
                      Number(g.informed_opme_value) +
                      Number(g.informed_gases_value);
                    return (
                      <tr key={g.id} className="hover:bg-slate-50">
                        <td className="py-3 px-4 font-mono font-bold text-slate-900">
                          {g.guide_number}
                        </td>
                        <td className="py-3 px-4 text-slate-700">{g.guide_type}</td>
                        <td className="py-3 px-4 font-mono text-slate-600">
                          {g.beneficiary_card_masked || '—'}
                        </td>
                        <td className="py-3 px-4 text-slate-600">{g.execution_date || '—'}</td>
                        <td className="py-3 px-4 text-right text-slate-700">
                          {g.procedures_count}
                        </td>
                        <td className="py-3 px-4 text-right text-slate-700">
                          {formatBRL(g.informed_procedures_value)}
                        </td>
                        <td className="py-3 px-4 text-right text-slate-700">
                          {formatBRL(otherSum)}
                        </td>
                        <td className="py-3 px-4 text-right font-semibold text-slate-900">
                          {formatBRL(g.informed_total_value)}
                        </td>
                        <td className="py-3 px-4 text-right font-semibold text-slate-900">
                          {formatBRL(g.calculated_total_value)}
                        </td>
                        <td className="py-3 px-4">
                          {g.has_divergence ? (
                            <span className="px-2 py-0.5 rounded bg-red-100 text-red-800 font-semibold">
                              Divergente
                            </span>
                          ) : (
                            <span className="px-2 py-0.5 rounded bg-brand-100 text-brand-800 font-semibold">
                              Exato
                            </span>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            ) : (
              <div className="p-8 text-center text-sm text-slate-500">
                Nenhuma guia individual extraída para este tipo de mensagem.
              </div>
            )}
          </div>
        )}

        {/* Tab 3: XML Viewer */}
        {activeTab === 'xml' && (
          <div className="p-5 space-y-3">
            {job.is_purged ? (
              <div className="p-6 text-center text-sm text-slate-600 bg-slate-50 rounded-xl border border-slate-200">
                O conteúdo bruto do arquivo XML foi expurgado conforme a política de retenção LGPD,
                permanecendo apenas o relatório técnico de auditoria.
              </div>
            ) : (
              <>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => loadXml(false)}
                      className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${
                        !viewingSuggested
                          ? 'bg-slate-900 text-white'
                          : 'bg-slate-100 text-slate-700 hover:bg-slate-200'
                      }`}
                    >
                      XML Original (Intacto)
                    </button>
                    {job.has_suggested_copy && (
                      <button
                        type="button"
                        onClick={() => loadXml(true)}
                        className={`px-3 py-1.5 rounded-lg text-xs font-semibold ${
                          viewingSuggested
                            ? 'bg-brand-700 text-white'
                            : 'bg-brand-50 text-brand-800 hover:bg-brand-100'
                        }`}
                      >
                        Cópia Separada com Sugestões Financeiras/Hash
                      </button>
                    )}
                  </div>
                  {xmlData && (
                    <span className="text-xs text-slate-500">
                      {xmlData.total_lines} linhas • Codificação {xmlData.encoding}
                    </span>
                  )}
                </div>

                {xmlLoading ? (
                  <div className="p-8 text-center text-sm text-slate-500">
                    Descriptografando XML do cofre seguro...
                  </div>
                ) : xmlData ? (
                  <div className="rounded-xl border border-slate-800 bg-slate-950 text-slate-100 overflow-auto max-h-[600px] font-mono text-xs">
                    <table className="w-full border-collapse">
                      <tbody>
                        {xmlData.xml_text.split(/\r?\n/).map((lineText, idx) => {
                          const lineNumber = idx + 1;
                          const isHighlighted = highlightedLine === lineNumber;
                          return (
                            <tr
                              key={lineNumber}
                              id={`xml-line-${lineNumber}`}
                              className={
                                isHighlighted
                                  ? 'bg-amber-500/25 text-amber-100'
                                  : 'hover:bg-slate-900'
                              }
                            >
                              <td className="select-none text-right pr-3 pl-3 py-0.5 text-slate-500 border-r border-slate-800 w-14">
                                {lineNumber}
                              </td>
                              <td className="pl-3 pr-4 py-0.5 whitespace-pre">{lineText}</td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                ) : null}
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
};
