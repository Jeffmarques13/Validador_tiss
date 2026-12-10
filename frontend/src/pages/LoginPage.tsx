import React, { useState } from 'react';
import { AlertCircle, CheckCircle2, Lock, ShieldCheck } from 'lucide-react';
import { useAuth } from '../context/AuthContext';

export const LoginPage: React.FC = () => {
  const { login } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(email.trim(), password);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Falha ao autenticar.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-white flex flex-col lg:flex-row">
      {/* Corporate Green Institutional Panel */}
      <div className="lg:w-5/12 bg-brand-800 text-white p-8 lg:p-14 flex flex-col justify-between">
        <div>
          <div className="inline-flex items-center gap-3 mb-8">
            <div className="w-11 h-11 rounded-xl bg-white/15 backdrop-blur flex items-center justify-center border border-white/20">
              <ShieldCheck className="w-6 h-6 text-brand-200" />
            </div>
            <div>
              <h1 className="text-xl font-bold tracking-tight">Validador XML TISS</h1>
              <p className="text-xs text-brand-200">Padrão Oficial ANS • Saúde Suplementar</p>
            </div>
          </div>

          <h2 className="text-2xl lg:text-3xl font-bold leading-snug mb-4">
            Auditoria técnica, validação XSD e conformidade TUSS antes do envio às operadoras.
          </h2>
          <p className="text-brand-100 text-sm leading-relaxed mb-8">
            Plataforma corporativa para hospitais, clínicas, laboratórios e faturamento hospitalar,
            com verificação estrutural, vigência histórica de tabelas TUSS e conferência exata de
            somatórios para prevenção de glosas.
          </p>

          <ul className="space-y-3.5 text-sm text-brand-50">
            <li className="flex items-start gap-2.5">
              <CheckCircle2 className="w-5 h-5 text-brand-300 shrink-0 mt-0.5" />
              <span>Validação contra os Schemas XSD oficiais da ANS (TISS 3.x, 4.x e Monitoramento)</span>
            </li>
            <li className="flex items-start gap-2.5">
              <CheckCircle2 className="w-5 h-5 text-brand-300 shrink-0 mt-0.5" />
              <span>Verificação temporal de códigos TUSS considerando vigência na data do atendimento</span>
            </li>
            <li className="flex items-start gap-2.5">
              <CheckCircle2 className="w-5 h-5 text-brand-300 shrink-0 mt-0.5" />
              <span>Processamento 100% local e criptografado (LGPD — nenhum dado enviado a terceiros)</span>
            </li>
          </ul>
        </div>

        <div className="pt-8 border-t border-brand-700/80 text-xs text-brand-200 flex items-center gap-2">
          <Lock className="w-4 h-4 shrink-0" />
          <span>Ambiente controlado com trilha de auditoria e criptografia AES-256-GCM.</span>
        </div>
      </div>

      {/* Login Form */}
      <div className="flex-1 flex items-center justify-center p-6 sm:p-12 bg-slate-50">
        <div className="w-full max-w-md bg-white rounded-2xl border border-slate-200 shadow-sm p-8">
          <div className="mb-6">
            <h3 className="text-xl font-bold text-slate-900">Acesso Restrito</h3>
            <p className="text-sm text-slate-500 mt-1">
              Autentique-se com suas credenciais institucionais para acessar o validador.
            </p>
          </div>

          {error && (
            <div className="mb-5 p-3.5 rounded-lg bg-red-50 border border-red-200 text-red-800 text-sm flex items-start gap-2.5">
              <AlertCircle className="w-5 h-5 text-red-600 shrink-0 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label
                htmlFor="email"
                className="block text-xs font-semibold uppercase tracking-wider text-slate-600 mb-1.5"
              >
                E-mail Corporativo
              </label>
              <input
                id="email"
                type="email"
                required
                autoComplete="username"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="usuario@hospital.local"
                className="w-full px-3.5 py-2.5 rounded-lg border border-slate-300 text-sm focus:outline-none focus:ring-2 focus:ring-brand-600 focus:border-brand-600"
              />
            </div>

            <div>
              <label
                htmlFor="password"
                className="block text-xs font-semibold uppercase tracking-wider text-slate-600 mb-1.5"
              >
                Senha
              </label>
              <input
                id="password"
                type="password"
                required
                autoComplete="current-password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••••"
                className="w-full px-3.5 py-2.5 rounded-lg border border-slate-300 text-sm focus:outline-none focus:ring-2 focus:ring-brand-600 focus:border-brand-600"
              />
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full py-2.5 px-4 rounded-lg bg-brand-600 hover:bg-brand-700 disabled:opacity-60 text-white font-semibold text-sm shadow-sm transition-colors"
            >
              {submitting ? 'Autenticando...' : 'Entrar no Sistema'}
            </button>
          </form>

          <div className="mt-6 pt-5 border-t border-slate-100 text-xs text-slate-500 leading-relaxed">
            Todo acesso e manipulação de arquivos contendo dados assistenciais são registrados em
            log de auditoria conforme a Lei Geral de Proteção de Dados (Lei nº 13.709/2018).
          </div>
        </div>
      </div>
    </div>
  );
};
