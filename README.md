# Clearance: permission-aware agentic RAG

[![CI](https://github.com/DeeptiBaghel-hub/clearance/actions/workflows/ci.yml/badge.svg)](https://github.com/DeeptiBaghel-hub/clearance/actions/workflows/ci.yml)

Ask questions about a company's internal documents and get **cited, fact-checked answers, where each person only ever sees what their role allows.**

Built with **LangGraph** (a self-correcting agent), **Chroma locally / Neon Postgres + pgvector when `DATABASE_URL` is set**, **FastAPI** and **React**. Access rules are enforced *inside the vector search*, so a document you are not cleared for is never retrieved, graded, or put in a prompt. Every question is written to a tenant-scoped **audit log**.

| Answered, with live agent trace | Refused: outside this role's clearance |
|---|---|
| ![answer](docs/answered.png) | ![refusal](docs/refused.png) |

(The demo data is fictional. Two companies, Acme and Globex, deliberately disagree on the same facts so a cross-company leak would be obvious.)

## Why this is "agentic"

The agent is an explicit LangGraph state machine, not a single prompt. It decides, checks itself, and stops when it should:

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	route_question(route_question)
	direct_answer(direct_answer)
	retrieve(retrieve)
	grade_documents(grade_documents)
	rewrite_query(rewrite_query)
	generate(generate)
	verify_answer(verify_answer)
	no_answer(no_answer)
	__end__([<p>__end__</p>]):::last
	__start__ --> route_question;
	generate --> verify_answer;
	grade_documents -.-> generate;
	grade_documents -.-> no_answer;
	grade_documents -.-> rewrite_query;
	retrieve --> grade_documents;
	rewrite_query --> retrieve;
	route_question -.-> direct_answer;
	route_question -.-> retrieve;
	verify_answer -.-> __end__;
	verify_answer -.-> generate;
	verify_answer -.-> no_answer;
	direct_answer --> __end__;
	no_answer --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

*(Generated from the compiled graph by `backend/scripts/draw_graph.py`, so it cannot drift from the code.)*

| Step | What it does |
|---|---|
| **route_question** | Greetings and small talk are answered directly. Real questions go to retrieval. |
| **retrieve** | Permission-filtered vector search (tenant + the role's departments). |
| **grade_documents** | An LLM keeps only the passages that actually help answer the question. |
| **rewrite_query** | If nothing relevant was found, rewrite the search and try again (max 2 times). |
| **generate** | Answer using only the relevant passages, with `[n]` citations. |
| **verify_answer** | A fact-checker confirms every claim is supported. If not, redraft with the feedback (max 1 time). |
| **no_answer** | If it still cannot answer, say so. Never guess. The message never hints that restricted documents exist. |

The loops are bounded, so the agent cannot run forever or spend unlimited tokens.

## Security design (the interesting part)

- **Pre-filtering, not post-filtering.** The vector query itself carries `tenant == X AND department IN (role's departments)`. Forbidden text is never a candidate, so it cannot reach the grader, the generator, or the logs.
- **Defence in depth.** After retrieval, a second independent check raises an error if any result violates the caller's access. A bug in the filter cannot silently leak.
- **Fail closed.** An unknown role, no tenant, or an empty allow-list returns *no results* (Chroma itself errors on an empty list; the retriever handles it).
- **Identity never comes from the client.** The caller's tenant and role are read from the database row of the signed-in user and passed through LangGraph's `config`, not through the state a model can see.
- **Ingestion refuses to guess.** A document with an unknown department is rejected, never defaulted to something readable.
- **Prompt-injection hygiene.** Document text is wrapped as data and the prompts say never to follow instructions inside it. This reduces the risk; it does not eliminate it.
- **Audit log.** Who asked what, what they were cleared for, what each search retrieved, what was cited, and the outcome. Scoped per company: one company's admin can never read another's log.
- **Company document uploads.** Company admins can upload UTF-8 `.md` / `.txt` files, assign a department, and remove documents. Tenant identity comes from the signed-in account; the client cannot select another tenant. Files are limited to 200 KB.
- **Auth.** scrypt password hashes, JWT in an `httpOnly` cookie, per-account lockout after repeated failures, identical errors for unknown email vs wrong password, per-user hourly question limit, `Cache-Control: no-store` on every response.

## How it is tested

| Layer | What | Count |
|---|---|---|
| Permissions | For **every user x every document chunk** (96 combinations): never returns something they may not read, and never hides something they may. Tenant isolation, fail-closed cases, multi-chunk documents, a deliberately leaky store caught by the safety check | 15 |
| Agent control flow | Routing, the rewrite loop, giving up after the limit, redrafting on failed fact-check, and that **no forbidden text is ever shown to any model** (with a control proving the check is not vacuous), plus the streaming service, audit trail and error logging | 16 |
| API | Login, cookies, lockout, tampered/expired/`alg:none` tokens, SSE streaming, rate limit, admin-only audit scoped per company | 18 |
| Prompts and security helpers | Chains wired correctly, document text treated as data, token and password handling | 12 |
| Evals | Retrieval hit rate and zero-leak gate (used as a CI check) | 1 |
| Onboarding | First-admin bootstrap validation and tenant creation | 2 |
| Persistence | Neon ACL query safety, vector dimension validation, tenant-scoped document registry | 10 |
| Frontend | Streaming parser edge cases (chunk boundaries, malformed events) | 5 |
| Browser end-to-end | Real React app and real API in Chromium: sign in, ask, refusal, switching users, tenant isolation, audit log, dark mode, mobile (`e2e/journey.py`) | 26 checks |

All 74 backend tests run **without an API key** using scripted stand-ins for the LLM. I also **mutation-tested** the suite: deliberately removing the department filter, the tenant filter, the fail-closed guard, and the audit tenant scope each made tests fail, so the tests do catch real permission bugs.

Run the retrieval and access-control eval yourself: `python -m evals.run_retrieval` (add `--embeddings openai` for real embeddings).

## Run it

**Backend** (Python 3.11):

```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env     # set OPENAI_API_KEY and JWT_SECRET (see the file for how to generate one)
uvicorn app.main:create_app --factory --reload --port 8000
```

**Frontend** (Node 22), in another terminal:

```bash
cd frontend
npm install
npm run dev              # http://localhost:5173 (proxies /api to port 8000)
```

**Demo accounts** (password `demo-pass-2027`; set `SEED_DEMO_USERS=0` for a real deployment):

| Account | Company | Role | Can read |
|---|---|---|---|
| alice@acme.test | Acme | Employee | General, Engineering |
| hannah@acme.test | Acme | HR | General, HR |
| felix@acme.test | Acme | Finance | General, Finance |
| ada@acme.test | Acme | Admin | everything at Acme, plus the audit log |
| gary@globex.test | Globex | Employee | General, Engineering (Globex's documents) |

Try this: ask Alice and Hannah *"What is the CEO's base salary?"*, then ask Alice and Gary *"How many days of paid time off do I get?"*

Sign in as `ada@acme.test` to open **Documents** and try uploading a `.txt` or `.md` file. Choose a department, then sign in as an employee to confirm that the document is only available to roles cleared for that department. Admins can remove uploaded documents from search and use **Team** to add accounts. There is no public company signup; the first admin is provisioned privately. Do not upload sensitive company data to a public demo.

### Invite-only company onboarding

There is no public signup endpoint. Provision a tenant's first admin from a trusted shell in the backend environment, using the same persistent `DB_PATH` that the service will use:

```powershell
cd backend
python -m app.bootstrap_admin --tenant acme-corp --name "Company Admin" --email admin@example.com
```

The command prompts for a password and requires at least 12 characters. The first admin must change it at first sign-in. Company admins can then use **Team** to add employee, HR, finance, or additional admin accounts. The app creates a random temporary password, displays it once, and requires the new user to change it before using the app. Share that password securely; the app does not send email invitations.

For a real organization, disable demo users (`SEED_DEMO_USERS=0`) and provision the initial admin against the same production database. With Neon, set `DATABASE_URL` in the trusted shell so `python -m app.bootstrap_admin` writes to the hosted database; without it, the command only writes to local SQLite.

No OpenAI key yet? Run the whole stack with a scripted stand-in model (real app, fake LLM): `cd backend && uvicorn e2e_server:app --app-dir tests --port 8000`.

## Deploy a free demo

The public demo can run without an OpenAI API key. Set these environment variables on Render:

```text
LLM_MODE=demo
EMBEDDINGS=hashing
JWT_SECRET=<random string of at least 32 characters>
COOKIE_SECURE=1
SEED_DEMO_USERS=1
DEMO_PASSWORD=<strong password for fictional demo accounts only>
```

`LLM_MODE=demo` uses a deterministic stand-in model and `EMBEDDINGS=hashing` uses the offline embedding model. This is suitable for a live portfolio demo, but it is not real-model retrieval-quality evaluation.
The checked-in Render blueprint defaults to `SEED_DEMO_USERS=0` and does not create shared demo logins. Keep that setting for your company-specific deployment. Only turn demo seeding on for a public demo with fictional documents and a non-default password.

1. Create a Neon project on its Free plan. Neon currently lists the Free plan as permanent, **no credit card required**, with 1 GB Postgres storage per project and `pgvector` available. See [Neon pricing](https://neon.com/pricing).
2. Copy the **pooled** Neon connection string and add it as `DATABASE_URL` in the Render service's environment. Keep it secret; do not commit it or put it in Vercel. Render's free filesystem is ephemeral, so the app switches to Neon for users, audit records, uploaded document text, and vectors when this variable is set.
3. Keep `EMBEDDINGS=hashing` and `VECTOR_DIMENSIONS=1024` for a no-model-cost portfolio demo. For `text-embedding-3-small`, use `EMBEDDINGS=openai`, set `OPENAI_API_KEY` on Render, and use `VECTOR_DIMENSIONS=1536`; model API usage is billed separately.
4. Deploy the backend with [render.yaml](render.yaml), then replace `YOUR-RENDER-SERVICE.onrender.com` in [frontend/vercel.json](frontend/vercel.json) with the actual Render hostname. (The root-level [vercel.json](vercel.json) is also kept in sync for deployments configured with the repository root.)
5. Import the repository into Vercel as a React/Vite project with `frontend` as the root directory. Keep `/api` relative so the Vercel rewrite sends requests to Render.

Neon's free database is suitable for a small demo, not a production company workload: it can scale to zero after inactivity and has no uptime SLA or free automated backups. Render's free API also sleeps and loses local files on restarts; Neon preserves the application data. Do not upload sensitive company data to a public demo.

To add a real model later:

```text
LLM_MODE=openai
OPENAI_API_KEY=<server-side key only>
EMBEDDINGS=openai
OPENAI_MODEL=gpt-4o-mini
```

Never add `OPENAI_API_KEY` to a Vite variable or commit a `.env` file. Vite variables are visible to browser users.

## Project layout

```
backend/app/       config, security (roles -> departments), db/neon (users + audit + pgvector), ingest, retriever,
                   chains (LLM calls), graph (LangGraph agent), service (streaming + audit), main (API)
backend/data/      fictional documents: <company>/<name>.md with title + department front matter
backend/tests/     74 tests, no API key needed
backend/evals/     retrieval + access-control eval
frontend/          React + Vite (live trace, citations, clearance panel, audit view, dark mode)
e2e/journey.py     browser end-to-end test
```

## Honest limitations

- **Never run against a live OpenAI model in the environment where this was built.** Control flow, permissions, API, and UI are tested; the *quality* of the prompts and of the LLM grader and fact-checker on a real model is not. Run `python -m evals.run_retrieval --embeddings openai`, then ask real questions, before relying on it.
- **The corpus is tiny and fictional**, and the offline embeddings only capture word overlap. The eval is a regression gate, not a benchmark.
- **Permissions are by department, not per document**, and roles are static.
- **A fact-checker LLM reduces hallucination; it does not remove it.**
- **Deliberate trade-off:** when nothing is found the user is not told whether a restricted document exists. That avoids leaking its existence, at the cost of a less specific message.
- **Storage:** without `DATABASE_URL`, SQLite and Chroma are local-only. With `DATABASE_URL`, users, audit records, uploaded documents, and vectors use Neon/Postgres + pgvector. Uploaded documents are re-indexed from the database if vector rows are missing. Existing SQLite/Chroma data is not automatically migrated to Neon; provision a fresh admin and re-upload documents, or migrate data deliberately before switching.

## Ideas to extend

Conversation memory with a LangGraph checkpointer · per-document access lists · hybrid search with a reranker · human approval before answering sensitive questions · LangSmith tracing.

## Resume bullets (pick 2 to 3)

- Built a **permission-aware agentic RAG** system with **LangGraph**: a self-correcting agent that routes, retrieves, grades relevance, rewrites failed queries, drafts cited answers and fact-checks them, with bounded retry loops.
- Enforced **multi-tenant, role-based access inside Chroma and pgvector searches** with fail-closed filters and an independent safety check, so unauthorised documents never reach the LLM; added a tenant-scoped **audit log**.
- Wrote **74 automated backend tests plus a retrieval eval harness** (including user/document leak tests and Neon SQL ACL checks) that run in CI without model API keys.
- Built a **FastAPI + React** app with streaming (SSE) agent traces, cookie-based JWT auth with account lockout, and 26 browser end-to-end checks.

## Interview talking points

- *Why pre-filter instead of filtering results afterwards?* The forbidden text would already have been retrieved and handled; post-filtering can also return too few results.
- *What if the filter has a bug?* A second, independent check raises instead of returning, and tests include a deliberately leaky store.
- *Why not put the user in the LangGraph state?* State can be shown to models; identity travels in the run config instead.
- *How do you know the tests work?* I broke the permission code on purpose and watched them fail.
- *What would you do next?* Validate the Neon deployment against a real test cluster, evaluate with a real model, and add per-document ACLs and a reranker.
