import React, { useCallback, useEffect, useState } from 'react';
import {
  Check,
  CheckCheck,
  Copy,
  Download,
  FileSpreadsheet,
  Mail,
  Send,
  X,
} from 'lucide-react';
import { apiDownloadBlob, apiRequest } from '../api/client';

export interface AdjustmentItem {
  id: string;
  job_id: string;
  job_filename: string | null;
  operator_ans_code: string | null;
  guide_number: string | null;
  xml_line: number | null;
  table_code: string;
  divergence_type: string;
  xml_code: string;
  xml_description: string | null;
  suggested_code: string | null;
  suggested_description: string | null;
  suggested_source: string | null;
  similarity_score: number;
  decision: 'PENDING' | 'ACCEPTED' | 'REJECTED';
  final_code: string | null;
  final_description: string | null;
  justification: string | null;
  email_sent_at: string | null;
  email_recipients: string | null;
}

interface DraftEmail {
  recipients: string;
  subject: string;
  body: string;
  items_count: number;
  smtp_configured: boolean;
}

interface Props {
  jobId: string;
  onJumpToLine?: (line: number) => void;
  onCopyGenerated?: () => void;
}

const DIV_BADGE: Record<string, { label: string; cls: string }> = {
  DESCRIPTION_MISMATCH: {
    label: 'Descrição Divergente',
    cls: 'bg-amber-100 text-amber-800 border-amber-200',
  },
  CODE_NOT_FOUND: {
    label: 'Código Não Encontrado',
    cls: 'bg-rose-100 text-rose-800 border-rose-200',
  },
  CODE_EXPIRED: {
    label: 'Código Vencido',
    cls: 'bg-red-100 text-red-800 border-red-200',
  },
};

export const CodeDivergenceReviewTab: React.FC<Props> = ({
  jobId,
  onJumpToLine,
  onCopyGenerated,
}) => {
  const [items, setItems] = useState<AdjustmentItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Email modal state
  const [emailModalOpen, setEmailModalOpen] = useState(false);
  const [draft, setDraft] = useState<DraftEmail | null>(null);
  const [recipients, setRecipients] = useState('');
  const [subject, setSubject] = useState('');
  const [extraNotes, setExtraNotes] = useState('');
  const [sendingSmtp, setSendingSmtp] = useState(false);

  const loadAdjustments = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const rows = await apiRequest<AdjustmentItem[]>(`/api/adjustments/job/${jobId}`);
      setItems(rows);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao carregar divergências.');
    } finally {
      setLoading(false);
    }
  }, [jobId]);

  useEffect(() => {
    void loadAdjustments();
  }, [loadAdjustments]);

  const updateLocal = (id: string, patch: Partial<AdjustmentItem>) => {
    setItems((prev) => prev.map((it) => (it.id === id ? { ...it, ...patch } : it)));
  };

  const acceptAllWithSuggestions = () => {
    setItems((prev) =>
      prev.map((it) =>
        it.suggested_code || it.suggested_description
          ? {
              ...it,
              decision: 'ACCEPTED',
              final_code: it.final_code || it.suggested_code || it.xml_code,
              final_description:
                it.final_description || it.suggested_description || it.xml_description,
            }
          : it
      )
    );
  };

  const handleSaveDecisions = async () => {
    setSaving(true);
    setError(null);
    setFeedback(null);
    try {
      const res = await apiRequest<{
        updated_count: number;
        accepted_count: number;
        corrected_xml_copy_generated: boolean;
      }>(`/api/adjustments/job/${jobId}/apply`, {
        method: 'POST',
        body: JSON.stringify({
          decisions: items.map((it) => ({
            id: it.id,
            decision: it.decision,
            final_code: it.final_code,
            final_description: it.final_description,
            justification: it.justification,
          })),
        }),
      });
      setFeedback(
        `Decisões salvas (${res.accepted_count} ajuste(s) aceito(s)).` +
          (res.corrected_xml_copy_generated
            ? ' Cópia Corrigida do XML gerada (original preservado intacto) e ajustes adicionados à fila de Correções ERP.'
            : ' Ajustes registrados na fila de Correções ERP.')
      );
      if (res.corrected_xml_copy_generated && onCopyGenerated) {
        onCopyGenerated();
      }
      await loadAdjustments();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao salvar decisões.');
    } finally {
      setSaving(false);
    }
  };

  const openEmailComposer = async () => {
    setError(null);
    try {
      const res = await apiRequest<DraftEmail>('/api/adjustments/email-draft', {
        method: 'POST',
        body: JSON.stringify({ job_id: jobId }),
      });
      setDraft(res);
      setRecipients(res.recipients);
      setSubject(res.subject);
      setExtraNotes('');
      setEmailModalOpen(true);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'Aceite e salve pelo menos um ajuste antes de gerar o e-mail.'
      );
    }
  };

  const handleSendSmtp = async () => {
    setSendingSmtp(true);
    setError(null);
    try {
      const res = await apiRequest<{ message: string }>('/api/adjustments/send-email', {
        method: 'POST',
        body: JSON.stringify({
          job_id: jobId,
          recipients,
          subject,
          extra_notes: extraNotes,
        }),
      });
      setFeedback(res.message);
      setEmailModalOpen(false);
      await loadAdjustments();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao enviar e-mail via SMTP.');
    } finally {
      setSendingSmtp(false);
    }
  };

  const handleOpenMailto = async () => {
    if (!draft) return;
    const bodyText = extraNotes.trim()
      ? `${draft.body}\n\nObservações adicionais:\n${extraNotes.trim()}`
      : draft.body;
    const mailtoUrl = `mailto:${encodeURIComponent(recipients)}?subject=${encodeURIComponent(
      subject
    )}&body=${encodeURIComponent(bodyText)}`;
    window.location.href = mailtoUrl;

    // Mark as sent in queue
    try {
      await apiRequest('/api/adjustments/email-draft', {
        method: 'POST',
        body: JSON.stringify({
          job_id: jobId,
          recipients,
          subject,
          extra_notes: extraNotes,
          mark_as_sent: true,
        }),
      });
      await loadAdjustments();
    } catch {
      // ignore
    }
  };

  const handleCopyBody = async () => {
    if (!draft) return;
    const text = `Assunto: ${subject}\n\n${draft.body}${
      extraNotes.trim() ? `\n\nObservações:\n${extraNotes.trim()}` : ''
    }`;
    await navigator.clipboard.writeText(text);
    setFeedback('Texto do e-mail copiado para a área de transferência!');
  };

  const acceptedCount = items.filter((i) => i.decision === 'ACCEPTED').length;

  if (loading) {
    return (
      <div className="p-8 text-center text-sm text-slate-500">
        Carregando análise de divergências Código × Descrição...
      </div>
    );
  }

  return (
    <div className="p-5 space-y-4">
      {feedback && (
        <div className="p-3.5 rounded-xl bg-brand-50 border border-brand-200 text-brand-800 text-xs font-medium">
          {feedback}
        </div>
      )}
      {error && (
        <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 text-red-800 text-xs font-medium">
          {error}
        </div>
      )}

      {items.length === 0 ? (
        <div className="p-8 text-center text-sm text-slate-500 bg-slate-50 rounded-xl border border-dashed border-slate-200">
          Nenhuma divergência de Código × Descrição ou código pendente de revisão neste XML.
        </div>
      ) : (
        <>
          {/* Action Bar */}
          <div className="flex flex-wrap items-center justify-between gap-3 bg-slate-50 p-3.5 rounded-xl border border-slate-200">
            <div className="text-xs text-slate-600">
              <strong>{items.length}</strong> divergência(s) encontrada(s) •{' '}
              <strong className="text-brand-700">{acceptedCount}</strong> aceita(s) para correção
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={acceptAllWithSuggestions}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-xs font-semibold text-slate-700"
              >
                <CheckCheck className="w-4 h-4 text-brand-600" />
                Aceitar Todos c/ Sugestão
              </button>
              <button
                type="button"
                disabled={saving}
                onClick={() => void handleSaveDecisions()}
                className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg bg-brand-700 hover:bg-brand-800 disabled:opacity-50 text-xs font-semibold text-white shadow-sm"
              >
                <Check className="w-4 h-4" />
                {saving ? 'Salvando...' : 'Salvar Decisões & Gerar Cópia XML'}
              </button>
              <button
                type="button"
                disabled={acceptedCount === 0}
                onClick={() => void openEmailComposer()}
                className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 disabled:opacity-40 text-xs font-semibold text-white shadow-sm"
              >
                <Mail className="w-4 h-4" />
                Enviar E-mail p/ Correção no ERP
              </button>
            </div>
          </div>

          {/* Divergences List */}
          <div className="space-y-3">
            {items.map((item) => {
              const badge = DIV_BADGE[item.divergence_type] || {
                label: item.divergence_type,
                cls: 'bg-slate-100 text-slate-700 border-slate-200',
              };
              return (
                <div
                  key={item.id}
                  className={`rounded-xl border p-4 transition-colors ${
                    item.decision === 'ACCEPTED'
                      ? 'border-brand-300 bg-brand-50/30'
                      : item.decision === 'REJECTED'
                      ? 'border-slate-200 bg-slate-50/60 opacity-75'
                      : 'border-slate-200 bg-white'
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className={`px-2 py-0.5 rounded font-bold border ${badge.cls}`}>
                        {badge.label}
                      </span>
                      <span className="font-mono font-semibold text-slate-700 bg-slate-100 px-2 py-0.5 rounded">
                        Tabela {item.table_code}
                      </span>
                      {item.guide_number && (
                        <span className="text-slate-600">Guia nº {item.guide_number}</span>
                      )}
                      {item.xml_line && onJumpToLine && (
                        <button
                          type="button"
                          onClick={() => onJumpToLine(item.xml_line!)}
                          className="font-mono text-brand-700 hover:underline font-semibold"
                        >
                          Linha {item.xml_line}
                        </button>
                      )}
                      {item.email_sent_at && (
                        <span className="px-2 py-0.5 rounded bg-emerald-100 text-emerald-800 font-semibold">
                          E-mail enviado em {new Date(item.email_sent_at).toLocaleDateString('pt-BR')}
                        </span>
                      )}
                    </div>

                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => updateLocal(item.id, { decision: 'ACCEPTED' })}
                        className={`inline-flex items-center gap-1 px-3 py-1 rounded-lg text-xs font-semibold border ${
                          item.decision === 'ACCEPTED'
                            ? 'bg-brand-600 text-white border-brand-600'
                            : 'bg-white text-slate-700 border-slate-300 hover:bg-brand-50'
                        }`}
                      >
                        <Check className="w-3.5 h-3.5" /> Aceitar Ajuste
                      </button>
                      <button
                        type="button"
                        onClick={() => updateLocal(item.id, { decision: 'REJECTED' })}
                        className={`inline-flex items-center gap-1 px-3 py-1 rounded-lg text-xs font-semibold border ${
                          item.decision === 'REJECTED'
                            ? 'bg-slate-700 text-white border-slate-700'
                            : 'bg-white text-slate-700 border-slate-300 hover:bg-red-50'
                        }`}
                      >
                        <X className="w-3.5 h-3.5" /> Rejeitar
                      </button>
                    </div>
                  </div>

                  {/* Side-by-side comparison */}
                  <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 text-xs">
                    <div className="rounded-lg border border-rose-200 bg-rose-50/40 p-3">
                      <span className="text-[10px] font-bold uppercase text-rose-700 block mb-1">
                        Como veio no XML (Atual no ERP)
                      </span>
                      <p className="font-mono font-bold text-slate-900 text-sm">{item.xml_code}</p>
                      <p className="text-slate-700 mt-0.5">
                        {item.xml_description || '(sem descrição informada no XML)'}
                      </p>
                    </div>

                    <div className="rounded-lg border border-brand-200 bg-brand-50/40 p-3 space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="text-[10px] font-bold uppercase text-brand-800">
                          Ajuste Sugerido / Final ({item.suggested_source || 'Edição Manual'})
                        </span>
                        {item.similarity_score > 0 && (
                          <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-white border border-brand-200 text-brand-800">
                            Similaridade: {item.similarity_score}%
                          </span>
                        )}
                      </div>
                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                        <input
                          type="text"
                          value={item.final_code || ''}
                          onChange={(e) => updateLocal(item.id, { final_code: e.target.value })}
                          placeholder="Código correto"
                          className="rounded border border-slate-300 bg-white px-2.5 py-1 font-mono font-bold text-xs"
                        />
                        <input
                          type="text"
                          value={item.final_description || ''}
                          onChange={(e) =>
                            updateLocal(item.id, { final_description: e.target.value })
                          }
                          placeholder="Descrição oficial / ajustada"
                          className="sm:col-span-2 rounded border border-slate-300 bg-white px-2.5 py-1 text-xs"
                        />
                      </div>
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </>
      )}

      {/* Email Modal */}
      {emailModalOpen && draft && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4">
          <div className="w-full max-w-2xl rounded-2xl bg-white shadow-2xl border border-slate-200 overflow-hidden flex flex-col max-h-[90vh]">
            <div className="px-5 py-4 border-b border-slate-200 bg-slate-50 flex items-center justify-between">
              <div>
                <h3 className="text-base font-bold text-slate-900">
                  Enviar Solicitação de Correção para o ERP / TI
                </h3>
                <p className="text-xs text-slate-500">
                  {draft.items_count} ajuste(s) aceito(s) • 100% LGPD (nenhum dado de paciente incluído)
                </p>
              </div>
              <button
                type="button"
                onClick={() => setEmailModalOpen(false)}
                className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-200"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            <div className="p-5 space-y-3 overflow-y-auto flex-1 text-xs">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Destinatários (separados por vírgula)
                </label>
                <input
                  type="text"
                  value={recipients}
                  onChange={(e) => setRecipients(e.target.value)}
                  placeholder="cadastro@hospital.com.br, ti@hospital.com.br"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2"
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Assunto</label>
                <input
                  type="text"
                  value={subject}
                  onChange={(e) => setSubject(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2"
                />
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Prévia do E-mail (Pronto para Envio)
                </label>
                <pre className="whitespace-pre-wrap rounded-lg border border-slate-200 bg-slate-50 p-3 font-sans text-xs text-slate-700 max-h-56 overflow-y-auto">
                  {draft.body}
                </pre>
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">
                  Observação Adicional (Opcional)
                </label>
                <textarea
                  rows={2}
                  value={extraNotes}
                  onChange={(e) => setExtraNotes(e.target.value)}
                  placeholder="Ex.: Favor priorizar atualização antes do fechamento do lote semanal."
                  className="w-full rounded-lg border border-slate-300 px-3 py-2"
                />
              </div>
            </div>

            <div className="px-5 py-3.5 border-t border-slate-200 bg-slate-50 flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() =>
                    void apiDownloadBlob(
                      '/api/adjustments/export-excel',
                      'correcoes_erp.xlsx',
                      {
                        method: 'POST',
                        body: JSON.stringify({ job_id: jobId }),
                      }
                    )
                  }
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-xs font-semibold text-slate-700"
                >
                  <FileSpreadsheet className="w-4 h-4 text-emerald-700" />
                  Baixar Excel (.xlsx)
                </button>
                <button
                  type="button"
                  onClick={() => void handleCopyBody()}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 text-xs font-semibold text-slate-700"
                >
                  <Copy className="w-4 h-4" />
                  Copiar Texto
                </button>
                <button
                  type="button"
                  onClick={() => void handleOpenMailto()}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-brand-300 bg-brand-50 hover:bg-brand-100 text-xs font-semibold text-brand-800"
                >
                  <Mail className="w-4 h-4" />
                  Abrir no Outlook
                </button>
              </div>

              <button
                type="button"
                disabled={sendingSmtp || !draft.smtp_configured}
                onClick={() => void handleSendSmtp()}
                title={
                  draft.smtp_configured
                    ? 'Enviar diretamente via servidor SMTP corporativo com Excel anexo'
                    : 'Configure o servidor SMTP na tela Correções ERP & E-mail'
                }
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-brand-700 hover:bg-brand-800 disabled:opacity-40 text-xs font-semibold text-white"
              >
                <Send className="w-4 h-4" />
                {sendingSmtp ? 'Enviando...' : 'Enviar via SMTP (c/ Excel)'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
