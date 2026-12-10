# Validador XML TISS – ANS

Plataforma web corporativa para leitura, interpretação, auditoria e validação estrutural (XSD), terminológica (TUSS), financeira (`Decimal`), normativa e de conformidade LGPD para arquivos XML no Padrão TISS da Agência Nacional de Saúde Suplementar (ANS).

## Funcionalidades Implementadas

- **Importação Segura XML e ZIP**: Upload múltiplo com *drag-and-drop*, validação de tipo real (*magic bytes*), proteção contra XXE, DTD, XML Billion Laughs, Path Traversal (*ZipSlip*) e *ZipBomb*, visualizador XML numerado com salto direto para a linha da crítica e download íntegro do arquivo original.
- **Identificação Automática de Versão e Modalidade**: Detecção de namespace, `<Padrao>`/`<versaoPadrao>`, tipo de transação/mensagem, guias (Consulta, SP/SADT, Resumo de Internação, Honorários, Odontológica, Outras Despesas, Monitoramento), número do lote, operadora (via diretório oficial da ANS) e totais.
- **Motor XSD Oficial da ANS**: Catálogo versionado por componente com compilação isolada (`no_network=True`), suporte a pacotes `.zip` aninhados da ANS (Comunicação `04.00.01`, `04.01.00`, `04.02.00`, `04.03.00` e Monitoramento `01.03.00`–`01.05.00`), histórico oficial `gov.br/ans`, upload manual de pacotes `.zip` (incluindo séries `3.x`), aprovação administrativa em *staging* e *rollback*.
- **Motor Temporal TUSS + Tabelas Próprias & Exceções por Operadora**:
  - Validação temporal contra vigência (`data_inicio_vigencia` / `data_fim_vigencia`) nas tabelas oficiais **18** (Diárias/Taxas/Gases), **19** (Materiais/OPME), **20** (Medicamentos) e **22** (Procedimentos) — mais de **1,6 milhão de termos oficiais**.
  - Reconhecimento nativo das **Tabelas Próprias da ANS** (`00`, `90`, `98`, `99` — Tabela 87) sem reprovar indevidamente o XML.
  - Cadastro manual e importação em lote (`.csv` / `.xlsx`) de **Códigos Próprios e Exceções por Operadora (Registro ANS)** + botão **Revalidar XML** para reprocessar lotes existentes sem reenvio.
- **Motor Financeiro `Decimal` e Regras Complementares**: Conferência aritmética exata (`ROUND_HALF_UP`) de quantidades, fatores de redução/acréscimo, procedimentos, outras despesas, subtotais, total da guia e do lote, gerando cópia separada de sugestões sem alterar o original; validação de dígitos verificadores de CPF, CNPJ e CNS, unicidade de guias no lote, sequenciais de itens, datas por modalidade e hash MD5 do epílogo TISS.
- **Dashboard Real & Relatórios Exportáveis**: Indicadores reais calculados diretamente do banco de dados, histórico paginado e exportação em **PDF**, **Excel (`.xlsx`)** e **CSV** (protegido contra *formula injection*).
- **Segurança & LGPD**: Processamento 100% local (sem envio de dados de pacientes para serviços externos ou IA), criptografia em repouso **AES-256-GCM**, política configurável de retenção/modo *Zero-Storage*, expurgo seguro, RBAC (`ADMIN`, `AUDITOR`, `FATURISTA`, `LEITOR`), controle/revogação de sessões JWT e trilha imutável de auditoria.

## Como Executar Localmente

### 1. Backend (FastAPI + SQLAlchemy + Alembic)

```powershell
Copy-Item .env.example .env
Set-Location backend
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\uvicorn.exe app.main:app --reload --host 127.0.0.1 --port 8000
```

> Para utilizar **PostgreSQL** ou **Supabase** em produção, basta informar `DATABASE_URL=postgresql+psycopg://...` e `FILE_ENCRYPTION_KEY` no arquivo `.env` e executar `alembic upgrade head`.

### 2. Frontend (React + TypeScript + Tailwind CSS)

```powershell
Set-Location frontend
npm install
npm run dev
```

Acesse `http://localhost:5173`. Credenciais iniciais definidas no `.env` (padrão de desenvolvimento: `admin@hospital.local` / `Admin@Tiss2026!Seguro`).

## Testes Automatizados

```powershell
Set-Location backend
.\.venv\Scripts\pytest.exe -v
```
