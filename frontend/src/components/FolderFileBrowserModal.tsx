import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ArrowUp,
  Check,
  FileSpreadsheet,
  FileText,
  Folder,
  HardDrive,
  Search,
  X,
} from 'lucide-react';
import { apiRequest } from '../api/client';

interface BrowseShortcut {
  label: string;
  path: string;
}

interface BrowseDir {
  name: string;
  path: string;
}

interface BrowseFile {
  name: string;
  path: string;
  size_bytes: number;
  extension: string;
}

interface BrowseResponse {
  current_path: string;
  parent_path: string | null;
  shortcuts: BrowseShortcut[];
  drives: BrowseShortcut[];
  directories: BrowseDir[];
  files: BrowseFile[];
}

interface FolderFileBrowserModalProps {
  open: boolean;
  initialPath?: string;
  onClose: () => void;
  onSelect: (selectedPath: string) => void;
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export const FolderFileBrowserModal: React.FC<FolderFileBrowserModalProps> = ({
  open,
  initialPath,
  onClose,
  onSelect,
}) => {
  const [data, setData] = useState<BrowseResponse | null>(null);
  const [manualAddress, setManualAddress] = useState('');
  const [filterText, setFilterText] = useState('');
  const [selectedFile, setSelectedFile] = useState<BrowseFile | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const navigate = useCallback(async (targetPath?: string) => {
    setLoading(true);
    setError(null);
    setSelectedFile(null);
    setFilterText('');
    try {
      const qs = targetPath ? `?path=${encodeURIComponent(targetPath)}` : '';
      const res = await apiRequest<BrowseResponse>(
        `/api/catalog/custom-codes/sources/browse${qs}`
      );
      setData(res);
      setManualAddress(res.current_path);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Não foi possível abrir o diretório.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (open) {
      void navigate(initialPath?.trim() || undefined);
    }
  }, [open, initialPath, navigate]);

  const filteredDirs = useMemo(() => {
    if (!data) return [];
    const q = filterText.trim().toLowerCase();
    return q
      ? data.directories.filter((d) => d.name.toLowerCase().includes(q))
      : data.directories;
  }, [data, filterText]);

  const filteredFiles = useMemo(() => {
    if (!data) return [];
    const q = filterText.trim().toLowerCase();
    return q
      ? data.files.filter((f) => f.name.toLowerCase().includes(q))
      : data.files;
  }, [data, filterText]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
      <div className="w-full max-w-4xl rounded-2xl bg-white shadow-2xl border border-slate-200 flex flex-col max-h-[85vh] overflow-hidden">
        {/* Header */}
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between bg-slate-50">
          <div>
            <h3 className="text-base font-bold text-slate-900">
              Procurar Pasta, Planilha ou PDF
            </h3>
            <p className="text-xs text-slate-500">
              Navegue até a pasta desejada e clique em <strong>Selecionar Esta Pasta</strong> ou
              selecione um arquivo <code>.xlsx</code>, <code>.xls</code>, <code>.csv</code> ou{' '}
              <code>.pdf</code>.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-200"
            aria-label="Fechar"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Address Bar & Quick Navigation */}
        <div className="px-5 py-3 border-b border-slate-200 space-y-2.5 bg-white">
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void navigate(manualAddress);
            }}
            className="flex items-center gap-2"
          >
            <button
              type="button"
              disabled={!data?.parent_path || loading}
              onClick={() => data?.parent_path && void navigate(data.parent_path)}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 disabled:opacity-40 text-xs font-semibold text-slate-700"
              title="Subir uma pasta"
            >
              <ArrowUp className="w-4 h-4" />
              Voltar
            </button>
            <input
              type="text"
              value={manualAddress}
              onChange={(e) => setManualAddress(e.target.value)}
              placeholder="C:\..."
              className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-mono text-slate-800"
            />
            <button
              type="submit"
              disabled={loading}
              className="px-3.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-900 text-white text-xs font-semibold"
            >
              Ir
            </button>
          </form>

          <div className="flex flex-wrap items-center gap-1.5">
            {data?.shortcuts.map((sc) => (
              <button
                key={sc.path}
                type="button"
                onClick={() => void navigate(sc.path)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-brand-50 hover:bg-brand-100 text-brand-800 text-[11px] font-semibold border border-brand-200"
              >
                <Folder className="w-3.5 h-3.5" />
                {sc.label}
              </button>
            ))}
            {data?.drives.map((drv) => (
              <button
                key={drv.path}
                type="button"
                onClick={() => void navigate(drv.path)}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md bg-slate-100 hover:bg-slate-200 text-slate-700 text-[11px] font-semibold border border-slate-200"
              >
                <HardDrive className="w-3.5 h-3.5" />
                {drv.label}
              </button>
            ))}
          </div>

          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-2.5" />
            <input
              type="text"
              value={filterText}
              onChange={(e) => setFilterText(e.target.value)}
              placeholder="Filtrar pastas ou planilhas neste diretório..."
              className="w-full pl-8 pr-3 py-1.5 rounded-lg border border-slate-200 bg-slate-50 text-xs"
            />
          </div>
        </div>

        {/* Directory Listing */}
        <div className="flex-1 overflow-y-auto p-4 min-h-[260px]">
          {error && (
            <div className="mb-3 rounded-lg bg-red-50 border border-red-200 p-3 text-xs text-red-800">
              {error}
            </div>
          )}

          {loading ? (
            <div className="py-12 text-center text-xs text-slate-500">
              Carregando conteúdo da pasta...
            </div>
          ) : (
            <div className="space-y-1">
              {filteredDirs.map((dir) => (
                <button
                  key={dir.path}
                  type="button"
                  onClick={() => void navigate(dir.path)}
                  className="w-full flex items-center justify-between px-3 py-2 rounded-lg hover:bg-slate-100 text-left transition-colors"
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    <Folder className="w-4 h-4 text-amber-500 shrink-0" />
                    <span className="text-xs font-semibold text-slate-800 truncate">
                      {dir.name}
                    </span>
                  </div>
                  <span className="text-[11px] text-slate-400 shrink-0">Abrir pasta →</span>
                </button>
              ))}

              {filteredFiles.map((file) => {
                const isSelected = selectedFile?.path === file.path;
                return (
                  <button
                    key={file.path}
                    type="button"
                    onClick={() => setSelectedFile(file)}
                    onDoubleClick={() => {
                      onSelect(file.path);
                      onClose();
                    }}
                    className={`w-full flex items-center justify-between px-3 py-2 rounded-lg text-left transition-colors ${
                      isSelected
                        ? 'bg-brand-50 border border-brand-300'
                        : 'hover:bg-slate-50 border border-transparent'
                    }`}
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      {file.extension === '.pdf' ? (
                        <FileText className="w-4 h-4 text-rose-600 shrink-0" />
                      ) : (
                        <FileSpreadsheet className="w-4 h-4 text-brand-600 shrink-0" />
                      )}
                      <span className="text-xs font-medium text-slate-900 truncate">
                        {file.name}
                      </span>
                    </div>
                    <span className="text-[11px] font-mono text-slate-500 shrink-0">
                      {formatSize(file.size_bytes)}
                    </span>
                  </button>
                );
              })}

              {filteredDirs.length === 0 && filteredFiles.length === 0 && (
                <div className="py-10 text-center text-xs text-slate-500">
                  Nenhuma subpasta, planilha ou PDF (.xlsx, .xls, .csv, .txt, .pdf) encontrado neste local.
                </div>
              )}
            </div>
          )}
        </div>

        {/* Footer Actions */}
        <div className="px-5 py-3.5 border-t border-slate-200 bg-slate-50 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="text-[11px] text-slate-600 truncate">
            {selectedFile ? (
              <span>
                Arquivo selecionado:{' '}
                <strong className="font-mono text-brand-800">{selectedFile.name}</strong>
              </span>
            ) : (
              <span>
                Pasta atual:{' '}
                <strong className="font-mono text-slate-800">{data?.current_path || '—'}</strong>
              </span>
            )}
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={onClose}
              className="px-3.5 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-xs font-semibold text-slate-700"
            >
              Cancelar
            </button>
            <button
              type="button"
              disabled={!data?.current_path}
              onClick={() => {
                if (data?.current_path) {
                  onSelect(data.current_path);
                  onClose();
                }
              }}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-brand-300 bg-brand-50 hover:bg-brand-100 disabled:opacity-50 text-xs font-semibold text-brand-800"
            >
              <Folder className="w-4 h-4" />
              Selecionar Esta Pasta
            </button>
            <button
              type="button"
              disabled={!selectedFile}
              onClick={() => {
                if (selectedFile) {
                  onSelect(selectedFile.path);
                  onClose();
                }
              }}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-brand-700 hover:bg-brand-800 disabled:opacity-40 text-xs font-semibold text-white"
            >
              <Check className="w-4 h-4" />
              Selecionar Arquivo
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
