import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  ExternalLink,
  FileArchive,
  FileCode2,
  Trash2,
  UploadCloud,
  XCircle,
} from 'lucide-react';
import { apiDownloadBlob, apiRequest } from '../api/client';

interface ImportedJobItem {
  id: string;
  operator_registration_number: string | null;
  operator_name: string | null;
  original_filename: string;
  file_size_bytes: number;
  detected_tiss_version: string | null;
  message_type: string;
  guide_type: string | null;
  lot_number: string | null;
  guides_count: number;
  informed_total_value: string | null;
  status: string;
  critical_errors_count: number;
  structural_errors_count: number;
  warnings_count: number;
  imported_at: string;
  is_purged: boolean;
}

interface BatchUploadResult {
  batch_id: string;
  batch_name: string;
  source_type: string;
  total_files: number;
  approved_count: number;
  warning_count: number;
  rejected_count: number;
  jobs: ImportedJobItem[];
}

interface CatalogPreflight {
  active_tuss_tables: Array<{ table_code: string }>;
}

interface XsdPreflight {
  versions: Array<{ component: string; status: string }>;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function formatBRL(val: string | null): string {
  if (val === null || val === undefined) return 'Não aplicável';
  const num = Number(val);
  if (!Number.isFinite(num)) return val;
  return new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(num);
}

export const ImportXmlPage: React.FC = () => {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<BatchUploadResult | null>(null);
  const [catalogWarning, setCatalogWarning] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    Promise.all([
      apiRequest<CatalogPreflight>('/api/catalog/tuss'),
      apiRequest<XsdPreflight>('/api/catalog/xsd'),
    ])
      .then(([tussCatalog, xsdCatalog]) => {
        if (!active) return;
        const missing: string[] = [];
        if (!xsdCatalog.versions.some((version) => version.component === 'COMUNICACAO' && version.status === 'ACTIVE')) {
          missing.push('schema XSD de Comunicação ativo');
        }
        if (!tussCatalog.active_tuss_tables.some((table) => table.table_code === '22')) {
          missing.push('catálogo TUSS 22 ativo');
        }
        setCatalogWarning(
          missing.length
            ? `Validações podem ser reprovadas porque falta: ${missing.join(' e ')}. Carregue o catálogo na área de versões antes de validar.`
            : null
        );
      })
      .catch(() => {
        if (active) {
          setCatalogWarning('Não foi possível confirmar os catálogos ativos. Verifique a área de versões antes de confiar no resultado da validação.');
        }
      });
    return () => {
      active = false;
    };
  }, []);

  const appendFiles = (incoming: FileList | File[]) => {
    setError(null);
    const arr = Array.from(incoming);
    const valid: File[] = [];
    for (const f of arr) {
      const lower = f.name.toLowerCase();
      if (!lower.endsWith('.xml') && !lower.endsWith('.zip')) {
        setError(`O arquivo "${f.name}" foi ignorado. Selecione apenas arquivos .xml ou pacotes .zip.`);
        continue;
      }
      valid.push(f);
    }
    setSelectedFiles((prev) => {
      const existingNames = new Set(prev.map((p) => `${p.name}:${p.size}`));
      const unique = valid.filter((v) => !existingNames.has(`${v.name}:${v.size}`));
      return [...prev, ...unique];
    });
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    setDragging(false);
    if (e.dataTransfer.files?.length) {
      appendFiles(e.dataTransfer.files);
    }
  };

  const handleRemoveFile = (index: number) => {
    setSelectedFiles((prev) => prev.filter((_, idx) => idx !== index));
  };

  const handleUpload = async () => {
    if (!selectedFiles.length) return;
    setUploading(true);
    setError(null);
    try {
      const formData = new FormData();
      for (const file of selectedFiles) {
        formData.append('files', file);
      }
      const res = await apiRequest<BatchUploadResult>('/api/validations/upload', {
        method: 'POST',
        body: formData,
      });
      setResult(res);
      setSelectedFiles([]);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao importar arquivos XML.');
    } finally {
      setUploading(false);
    }
  };

  const renderStatus = (status: string) => {
    if (status === 'APROVADO') {
      return (
        <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-brand-100 text-brand-800">
          <CheckCircle2 className="w-3.5 h-3.5" /> Aprovado
        </span>
      );
    }
    if (status === 'APROVADO_COM_ALERTAS') {
      return (
        <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-amber-100 text-amber-800">
          <AlertTriangle className="w-3.5 h-3.5" /> Com Alertas
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-semibold bg-red-100 text-red-800">
        <XCircle className="w-3.5 h-3.5" /> Reprovado
      </span>
    );
  };

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-slate-900">Importação e Validação XML TISS</h2>
        <p className="text-sm text-slate-500 mt-0.5">
          Envie um ou mais arquivos XML TISS (ou pacotes ZIP contendo lotes XML) para leitura,
          identificação automática de versão e auditoria completa.
        </p>
      </div>

      {catalogWarning && (
        <div role="status" className="flex flex-col gap-2 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900 sm:flex-row sm:items-center sm:justify-between">
          <span>{catalogWarning}</span>
          <Link to="/catalogo" className="shrink-0 font-semibold underline underline-offset-2">
            Abrir Catálogos
          </Link>
        </div>
      )}

      {/* Drag and Drop Area */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={handleDrop}
        className={`bg-white rounded-2xl border-2 border-dashed p-8 text-center transition-colors ${
          dragging
            ? 'border-brand-600 bg-brand-50/50'
            : 'border-slate-300 hover:border-brand-500'
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          accept=".xml,.zip,text/xml,application/xml,application/zip"
          className="hidden"
          onChange={(e) => {
            if (e.target.files) appendFiles(e.target.files);
            e.target.value = '';
          }}
        />
        <div className="w-14 h-14 mx-auto rounded-2xl bg-brand-50 text-brand-700 flex items-center justify-center mb-4">
          <UploadCloud className="w-8 h-8" />
        </div>
        <h3 className="text-base font-bold text-slate-900">
          Arraste e solte arquivos XML TISS aqui
        </h3>
        <p className="text-xs text-slate-500 mt-1 max-w-xl mx-auto">
          Suporta importação simultânea de múltiplos arquivos <code>.xml</code> ou pacotes compactados{' '}
          <code>.zip</code> com verificação anti-XXE, anti-ZipSlip e criptografia local AES-256-GCM.
        </p>
        <div className="mt-5">
          <button
            type="button"
            onClick={() => inputRef.current?.click()}
            className="px-5 py-2.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white text-sm font-semibold shadow-sm"
          >
            Selecionar Arquivos no Computador
          </button>
        </div>
      </div>

      {error && (
        <div className="p-4 rounded-xl bg-red-50 border border-red-200 text-red-800 text-sm">
          {error}
        </div>
      )}

      {/* Queued Files List */}
      {selectedFiles.length > 0 && (
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
          <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between">
            <span className="text-sm font-bold text-slate-900">
              Arquivos Selecionados ({selectedFiles.length})
            </span>
            <button
              type="button"
              onClick={() => setSelectedFiles([])}
              className="text-xs text-slate-500 hover:text-red-600 font-medium"
            >
              Limpar seleção
            </button>
          </div>
          <ul className="divide-y divide-slate-100 max-h-64 overflow-y-auto">
            {selectedFiles.map((f, index) => (
              <li key={`${f.name}-${index}`} className="px-5 py-3 flex items-center justify-between text-sm">
                <div className="flex items-center gap-3 min-w-0">
                  {f.name.toLowerCase().endsWith('.zip') ? (
                    <FileArchive className="w-5 h-5 text-amber-600 shrink-0" />
                  ) : (
                    <FileCode2 className="w-5 h-5 text-brand-600 shrink-0" />
                  )}
                  <span className="font-medium text-slate-800 truncate">{f.name}</span>
                  <span className="text-xs text-slate-500 shrink-0">{formatBytes(f.size)}</span>
                </div>
                <button
                  type="button"
                  onClick={() => handleRemoveFile(index)}
                  className="p-1.5 text-slate-400 hover:text-red-600 rounded"
                  title="Remover da fila"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </li>
            ))}
          </ul>
          <div className="p-4 bg-slate-50 border-t border-slate-200 flex justify-end">
            <button
              type="button"
              disabled={uploading}
              onClick={handleUpload}
              className="px-6 py-2.5 rounded-lg bg-brand-700 hover:bg-brand-800 disabled:opacity-60 text-white text-sm font-semibold shadow-sm"
            >
              {uploading ? 'Processando e Validando XML...' : 'Iniciar Validação TISS'}
            </button>
          </div>
        </div>
      )}

      {/* Batch Upload Results */}
      {result && (
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
          <div className="p-5 border-b border-slate-200 bg-brand-50/40 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
            <div>
              <h3 className="text-base font-bold text-slate-900">
                Resultado da Importação ({result.total_files} arquivo(s) analisado(s))
              </h3>
              <p className="text-xs text-slate-600 mt-0.5">{result.batch_name}</p>
            </div>
            <div className="flex items-center gap-2 text-xs font-semibold">
              <span className="px-2.5 py-1 rounded bg-brand-100 text-brand-800">
                Aprovados: {result.approved_count}
              </span>
              <span className="px-2.5 py-1 rounded bg-amber-100 text-amber-800">
                Com Alertas: {result.warning_count}
              </span>
              <span className="px-2.5 py-1 rounded bg-red-100 text-red-800">
                Reprovados: {result.rejected_count}
              </span>
            </div>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm border-collapse">
              <thead>
                <tr className="bg-slate-50 text-xs uppercase text-slate-600 border-b border-slate-200">
                  <th className="py-3 px-4">Arquivo / Tamanho</th>
                  <th className="py-3 px-4">Operadora</th>
                  <th className="py-3 px-4">Data Importação</th>
                  <th className="py-3 px-4">Versão TISS</th>
                  <th className="py-3 px-4">Tipo de Mensagem</th>
                  <th className="py-3 px-4">Nº Lote</th>
                  <th className="py-3 px-4 text-right">Qtd. Guias</th>
                  <th className="py-3 px-4 text-right">Valor Total</th>
                  <th className="py-3 px-4">Status</th>
                  <th className="py-3 px-4 text-right">Ações</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {result.jobs.map((job) => (
                  <tr key={job.id} className="hover:bg-slate-50">
                    <td className="py-3 px-4">
                      <Link
                        to={`/validacoes/${job.id}`}
                        className="font-semibold text-brand-700 hover:underline block"
                      >
                        {job.original_filename}
                      </Link>
                      <span className="text-xs text-slate-500">
                        {formatBytes(job.file_size_bytes)}
                      </span>
                    </td>
                    <td className="py-3 px-4 text-xs text-slate-700">
                      {job.operator_name || (job.operator_registration_number
                        ? `Registro ANS ${job.operator_registration_number}`
                        : 'Não identificada')}
                    </td>
                    <td className="py-3 px-4 text-xs text-slate-600">
                      {new Date(job.imported_at).toLocaleString('pt-BR')}
                    </td>
                    <td className="py-3 px-4 font-mono text-xs font-semibold text-slate-800">
                      {job.detected_tiss_version ? `TISS ${job.detected_tiss_version}` : 'Não ident.'}
                    </td>
                    <td className="py-3 px-4 text-xs text-slate-700">
                      <span className="font-medium block">{job.message_type}</span>
                      {job.guide_type && (
                        <span className="text-slate-500">{job.guide_type}</span>
                      )}
                    </td>
                    <td className="py-3 px-4 font-mono text-xs text-slate-700">
                      {job.lot_number || '—'}
                    </td>
                    <td className="py-3 px-4 text-right font-semibold text-slate-800">
                      {job.guides_count}
                    </td>
                    <td className="py-3 px-4 text-right font-medium text-slate-800">
                      {formatBRL(job.informed_total_value)}
                    </td>
                    <td className="py-3 px-4">{renderStatus(job.status)}</td>
                    <td className="py-3 px-4 text-right">
                      <div className="inline-flex items-center gap-2">
                        <Link
                          to={`/validacoes/${job.id}`}
                          className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold"
                        >
                          <ExternalLink className="w-3.5 h-3.5" />
                          Relatório & XML
                        </Link>
                        {!job.is_purged && (
                          <button
                            type="button"
                            onClick={() =>
                              apiDownloadBlob(
                                `/api/validations/${job.id}/download-original`,
                                job.original_filename
                              )
                            }
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-xs font-semibold"
                            title="Baixar arquivo XML original sem alterações"
                          >
                            <Download className="w-3.5 h-3.5" />
                            Original
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
};
