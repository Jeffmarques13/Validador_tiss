import React, { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  CheckCircle2,
  Copy,
  FileSpreadsheet,
  Mail,
  RefreshCw,
  Send,
  Settings,
} from 'lucide-react';
import { apiDownloadBlob, apiRequest } from '../api/client';
import { useAuth } from '../context/AuthContext';
import type { AdjustmentItem } from '../components/CodeDivergenceReviewTab';

interface SmtpConfig {
  enabled: boolean;
  smtp_host: string;
  smtp_port: number;
  use_tls: boolean;
  username: string;
  has_password: boolean;
  sender_email: string;
  default_recipients: string;
  default_subject_prefix: string;
}

export const ErpCorrectionsPage: React.FC = () => {
  const { user } = useAuth();
  const isAdmin = user?.role === 'ADMIN';

  const [queue, setQueue] = useState<AdjustmentItem[]>([]);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [onlyUnsent, setOnlyUnsent] = useState(true);
  const [loading, setLoading] = useState(true);

  const [smtp, setSmtp] = useState<SmtpConfig | null>(null);
  const [smtpPassword, setSmtpPassword] = useState('');
  const [showSmtpPanel, setShowSmtpPanel] = useState(false);

  const [recipients, setRecipients] = useState('');
  const [subject, setSubject] = useState('');
  const [extraNotes, setExtraNotes] = useState('');
  const [sending, setSending] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [rows, smtpCfg] = await Promise.all([
        apiRequest<AdjustmentItem[]>(
          `/api/adjustments/queue?decision=ACCEPTED&only_unsent=${onlyUnsent ? 'true' : 'false'}`
        ),
        apiRequest<SmtpConfig>('/api/adjustments/smtp-config'),
      ]);
      setQueue(rows);
      setSelectedIds(new Set(rows.filter((r) => !r.email_sent_at).map((r) => r.id)));
      setSmtp(smtpCfg);
      if (!recipients && smtpCfg.default_recipients) {
        setRecipients(smtpCfg.default_recipients);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao carregar fila de correções ERP.');
    } finally {
      setLoading(false);
    }
  }, [onlyUnsent, recipients]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const chosenIds = Array.from(selectedIds);

  const handleExportExcel = async () => {
    if (!chosenIds.length) return;
    await apiDownloadBlob('/api/adjustments/export-excel', 'correcoes_erp_consolidado.xlsx', {
      method: 'POST',
      body: JSON.stringify({ adjustment_ids: chosenIds }),
    });
  };

  const handleOpenOutlookOrCopy = async (mode: 'mailto' | 'copy') => {
    if (!chosenIds.length) return;
    setError(null);
    setMessage(null);
    try {
      const draft = await apiRequest<{
        recipients: string;
        subject: string;
        body: string;
      }>('/api/adjustments/email-draft', {
        method: 'POST',
        body: JSON.stringify({
          adjustment_ids: chosenIds,
          recipients: recipients || undefined,
          subject: subject || undefined,
          extra_notes: extraNotes || undefined,
          mark_as_sent: mode === 'mailto',
        }),
      });
      if (mode === 'copy') {
        await navigator.clipboard.writeText(`Assunto: ${draft.subject}\n\n${draft.body}`);
        setMessage('E-mail consolidado copiado para a área de transferência!');
      } else {
        window.location.href = `mailto:${encodeURIComponent(
          draft.recipients
        )}?subject=${encodeURIComponent(draft.subject)}&body=${encodeURIComponent(draft.body)}`;
        setMessage('E-mail consolidado aberto no cliente padrão e marcado como enviado.');
        await loadData();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao gerar e-mail.');
    }
  };

  const handleSendSmtp = async () => {
    if (!chosenIds.length) return;
    setSending(true);
    setError(null);
    setMessage(null);
    try {
      const res = await apiRequest<{ message: string }>('/api/adjustments/send-email', {
        method: 'POST',
        body: JSON.stringify({
          adjustment_ids: chosenIds,
          recipients,
          subject: subject || undefined,
          extra_notes: extraNotes || undefined,
        }),
      });
      setMessage(res.message);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao enviar via SMTP.');
    } finally {
      setSending(false);
    }
  };

  const handleSaveSmtp = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!smtp) return;
    setError(null);
    setMessage(null);
    try {
      const updated = await apiRequest<SmtpConfig>('/api/adjustments/smtp-config', {
        method: 'PUT',
        body: JSON.stringify({
          enabled: smtp.enabled,
          smtp_host: smtp.smtp_host,
          smtp_port: smtp.smtp_port,
          use_tls: smtp.use_tls,
          username: smtp.username,
          password: smtpPassword || undefined,
          sender_email: smtp.sender_email,
          default_recipients: smtp.default_recipients,
          default_subject_prefix: smtp.default_subject_prefix,
        }),
      });
      setSmtp(updated);
      setSmtpPassword('');
      setRecipients(updated.default_recipients);
      setMessage('Configuração SMTP corporativa salva com senha criptografada (AES-256-GCM).');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Erro ao salvar SMTP.');
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h2 className="text-2xl font-bold text-slate-900">
            Correções de Códigos no ERP & Envio de E-mail
          </h2>
          <p className="text-sm text-slate-500 mt-0.5">
            Fila consolidada de ajustes aceitos nos XMLs para notificar o setor de TI/Cadastro e
            evitar reincidência nos próximos faturamentos.
          </p>
        </div>

        <div className="flex items-center gap-2">
          {isAdmin && (
            <button
              type="button"
              onClick={() => setShowSmtpPanel(!showSmtpPanel)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700"
            >
              <Settings className="w-4 h-4 text-brand-700" />
              Configurar SMTP
            </button>
          )}
          <button
            type="button"
            onClick={() => void loadData()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            Atualizar
          </button>
        </div>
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

      {/* Optional SMTP Settings Panel (ADMIN) */}
      {isAdmin && showSmtpPanel && smtp && (
        <form
          onSubmit={handleSaveSmtp}
          className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4"
        >
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-bold text-slate-900">
              Servidor SMTP Corporativo (Senha protegida por AES-256-GCM)
            </h3>
            <label className="flex items-center gap-2 text-xs font-semibold text-slate-700">
              <input
                type="checkbox"
                checked={smtp.enabled}
                onChange={(e) => setSmtp({ ...smtp, enabled: e.target.checked })}
              />
              Habilitar envio direto via SMTP
            </label>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-4 gap-3 text-xs">
            <div className="md:col-span-2">
              <label className="block font-semibold text-slate-600 mb-1">Servidor SMTP</label>
              <input
                type="text"
                required
                value={smtp.smtp_host}
                onChange={(e) => setSmtp({ ...smtp, smtp_host: e.target.value })}
                placeholder="smtp.office365.com ou smtp.hospital.com.br"
                className="w-full rounded-lg border border-slate-300 px-3 py-2"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-600 mb-1">Porta</label>
              <input
                type="number"
                value={smtp.smtp_port}
                onChange={(e) => setSmtp({ ...smtp, smtp_port: Number(e.target.value) })}
                className="w-full rounded-lg border border-slate-300 px-3 py-2"
              />
            </div>
            <div className="flex items-end pb-2">
              <label className="flex items-center gap-2 font-semibold text-slate-700">
                <input
                  type="checkbox"
                  checked={smtp.use_tls}
                  onChange={(e) => setSmtp({ ...smtp, use_tls: e.target.checked })}
                />
                Usar STARTTLS
              </label>
            </div>
            <div>
              <label className="block font-semibold text-slate-600 mb-1">Usuário SMTP</label>
              <input
                type="text"
                value={smtp.username}
                onChange={(e) => setSmtp({ ...smtp, username: e.target.value })}
                className="w-full rounded-lg border border-slate-300 px-3 py-2"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-600 mb-1">
                Senha {smtp.has_password ? '(já salva — deixe vazio p/ manter)' : ''}
              </label>
              <input
                type="password"
                value={smtpPassword}
                onChange={(e) => setSmtpPassword(e.target.value)}
                className="w-full rounded-lg border border-slate-300 px-3 py-2"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-600 mb-1">E-mail Remetente</label>
              <input
                type="email"
                required
                value={smtp.sender_email}
                onChange={(e) => setSmtp({ ...smtp, sender_email: e.target.value })}
                placeholder="faturamento@hospital.com.br"
                className="w-full rounded-lg border border-slate-300 px-3 py-2"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-600 mb-1">
                Destinatários Padrão (TI / Cadastro)
              </label>
              <input
                type="text"
                value={smtp.default_recipients}
                onChange={(e) => setSmtp({ ...smtp, default_recipients: e.target.value })}
                placeholder="cadastro@hospital.com.br, ti@hospital.com.br"
                className="w-full rounded-lg border border-slate-300 px-3 py-2"
              />
            </div>
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              className="px-5 py-2 rounded-lg bg-brand-700 hover:bg-brand-800 text-white text-xs font-semibold"
            >
              Salvar Configuração SMTP
            </button>
          </div>
        </form>
      )}

      {/* Consolidated Email Dispatch Bar */}
      <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-3">
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
          <div>
            <label className="block font-semibold text-slate-600 mb-1">
              Destinatários do E-mail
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
            <label className="block font-semibold text-slate-600 mb-1">
              Assunto Personalizado (Opcional)
            </label>
            <input
              type="text"
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
              placeholder="Automático se vazio"
              className="w-full rounded-lg border border-slate-300 px-3 py-2"
            />
          </div>
          <div>
            <label className="block font-semibold text-slate-600 mb-1">
              Observação Adicional (Opcional)
            </label>
            <input
              type="text"
              value={extraNotes}
              onChange={(e) => setExtraNotes(e.target.value)}
              placeholder="Ex.: Atualizar tabela antes do próximo fechamento"
              className="w-full rounded-lg border border-slate-300 px-3 py-2"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100">
          <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
            <input
              type="checkbox"
              checked={onlyUnsent}
              onChange={(e) => setOnlyUnsent(e.target.checked)}
            />
            Mostrar apenas pendências ainda não enviadas por e-mail
          </label>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={chosenIds.length === 0}
              onClick={() => void handleExportExcel()}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 disabled:opacity-40 text-xs font-semibold text-slate-700"
            >
              <FileSpreadsheet className="w-4 h-4 text-emerald-700" />
              Baixar Excel ({chosenIds.length})
            </button>
            <button
              type="button"
              disabled={chosenIds.length === 0}
              onClick={() => void handleOpenOutlookOrCopy('copy')}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-100 disabled:opacity-40 text-xs font-semibold text-slate-700"
            >
              <Copy className="w-4 h-4" />
              Copiar E-mail
            </button>
            <button
              type="button"
              disabled={chosenIds.length === 0}
              onClick={() => void handleOpenOutlookOrCopy('mailto')}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-brand-300 bg-brand-50 hover:bg-brand-100 disabled:opacity-40 text-xs font-semibold text-brand-800"
            >
              <Mail className="w-4 h-4" />
              Abrir no Outlook
            </button>
            <button
              type="button"
              disabled={chosenIds.length === 0 || sending || !smtp?.enabled}
              onClick={() => void handleSendSmtp()}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-brand-700 hover:bg-brand-800 disabled:opacity-40 text-xs font-semibold text-white"
            >
              <Send className="w-4 h-4" />
              {sending ? 'Enviando...' : `Enviar via SMTP (${chosenIds.length})`}
            </button>
          </div>
        </div>
      </div>

      {/* Queue Table */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        {queue.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-500">
            Nenhum ajuste aceito pendente de envio. Revise divergências na aba{' '}
            <strong>Revisão Código × Descrição</strong> dentro de qualquer XML validado.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="bg-slate-50 uppercase text-slate-600 border-b border-slate-200">
                  <th className="py-3 px-4 w-10">Sel.</th>
                  <th className="py-3 px-4">Lote / Operadora</th>
                  <th className="py-3 px-4">Tabela</th>
                  <th className="py-3 px-4">Atual no ERP/XML</th>
                  <th className="py-3 px-4">Ajuste Aprovado</th>
                  <th className="py-3 px-4">Status E-mail</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {queue.map((item) => (
                  <tr key={item.id} className="hover:bg-slate-50">
                    <td className="py-3 px-4">
                      <input
                        type="checkbox"
                        checked={selectedIds.has(item.id)}
                        onChange={() => toggleSelect(item.id)}
                      />
                    </td>
                    <td className="py-3 px-4">
                      <Link
                        to={`/validacoes/${item.job_id}`}
                        className="font-semibold text-brand-700 hover:underline block"
                      >
                        {item.job_filename || item.job_id.slice(0, 8)}
                      </Link>
                      <span className="font-mono text-[11px] text-slate-500">
                        ANS: {item.operator_ans_code || 'N/I'}
                      </span>
                    </td>
                    <td className="py-3 px-4 font-mono font-semibold text-slate-700">
                      {item.table_code}
                    </td>
                    <td className="py-3 px-4">
                      <span className="font-mono font-bold text-rose-700 block">
                        {item.xml_code}
                      </span>
                      <span className="text-slate-600">{item.xml_description || '—'}</span>
                    </td>
                    <td className="py-3 px-4">
                      <span className="font-mono font-bold text-brand-800 block">
                        {item.final_code || item.suggested_code || item.xml_code}
                      </span>
                      <span className="text-slate-700">
                        {item.final_description || item.suggested_description || '—'}
                      </span>
                    </td>
                    <td className="py-3 px-4">
                      {item.email_sent_at ? (
                        <span className="px-2 py-0.5 rounded bg-brand-100 text-brand-800 font-semibold">
                          Enviado ({new Date(item.email_sent_at).toLocaleDateString('pt-BR')})
                        </span>
                      ) : (
                        <span className="px-2 py-0.5 rounded bg-amber-100 text-amber-800 font-semibold">
                          Pendente
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
