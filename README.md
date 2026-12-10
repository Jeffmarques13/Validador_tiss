# Validador XML TISS – ANS

Plataforma web corporativa para leitura, interpretação, auditoria e validação estrutural (XSD), terminológica (TUSS), financeira e normativa de arquivos XML no Padrão TISS da Agência Nacional de Saúde Suplementar (ANS).

## Status de Desenvolvimento

- **Fase 1 (Concluída)**: Auditoria de estrutura/ambiente, investigação dos canais oficiais da ANS (`gov.br/ans`, FTP Dados Abertos e OCL TUSS) e arquitetura modular.
- **Fase 2 (Concluída)**: Estrutura monorepo (`backend` FastAPI + SQLAlchemy 2.0 + Alembic e `frontend` React + TypeScript + Tailwind CSS), criptografia em repouso `AES-256-GCM`, autenticação JWT com revogação de sessão, RBAC (`ADMIN`, `AUDITOR`, `FATURISTA`, `LEITOR`), bloqueio anti-força-bruta e Dashboard corporativo conectado ao banco real.
- **Em execução contínua**: O fluxo de importação XML/ZIP, autenticação, histórico paginado, relatórios PDF/Excel/CSV, validação por XSD ativo e validação temporal das tabelas TUSS 19, 20 e 22 estão implementados. A interface administrativa carrega essas tabelas do pacote TUSS oficial já presente no catálogo local.
- **Ainda em desenvolvimento**: Importação e validação das demais tabelas TUSS, regras financeiras completas, atualização automatizada dos artefatos ANS, relatórios em lote e ampliação da cobertura de testes e governança LGPD.

## Recursos do catálogo e do histórico

- Na página **Versões & Tabelas TUSS**, um administrador pode consultar o histórico oficial TISS da ANS e baixar uma competência anterior. Os schemas são compilados e ficam em revisão; após a ativação, a validação seleciona automaticamente o XSD correspondente à versão declarada no XML.
- O cadastro oficial de operadoras ANS pode ser atualizado nessa mesma página. O histórico e os detalhes da validação exibem o nome fantasia da operadora identificada pelo `registroANS` (com razão social como alternativa). Sem correspondência no cadastro, a interface mostra o número do registro, sem inventar um nome.
- Códigos não encontrados nas tabelas TUSS ativas são apresentados como alertas não bloqueantes e permanecem sem validação positiva; podem ser códigos próprios da operadora/prestador. As tabelas 19 e 20 incluem planilhas grandes e a importação pode levar alguns minutos.
- No **Histórico de Validações**, a ação **Excluir** remove permanentemente o XML criptografado, o resultado e seus achados. A operação respeita o acesso do proprietário/administrador/auditor, atualiza ou remove o lote e conserva o evento de auditoria.

## Executar localmente

Em dois terminais PowerShell, na raiz do repositório:

```powershell
Set-Location .\backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

```powershell
Set-Location .\frontend
npm run dev
```

Abra `http://localhost:5173` para usar a aplicação ou `http://127.0.0.1:8000/docs` para testar a API. Os testes automatizados podem ser executados com:

```powershell
Set-Location .\backend
.\.venv\Scripts\python.exe -m pytest -q
```

## Tecnologias

- **Backend**: Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic, `lxml`, `defusedxml`, `cryptography` (`AES-256-GCM`), `bcrypt`, `PyJWT`, `openpyxl`, `reportlab`, `httpx`.
- **Frontend**: React 18, TypeScript, Vite, Tailwind CSS, `lucide-react`.
- **Banco de Dados**: Compatível com PostgreSQL / Supabase via `DATABASE_URL` e SQLite local em modo `WAL`.
