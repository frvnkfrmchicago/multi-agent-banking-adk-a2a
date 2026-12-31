# Multi-Agent Banking System (Udacity nd906, Course 4 project)

Three independent agents for Example National Bank, built with Google ADK and
talked to over the A2A protocol, all served by one `adk web --a2a` process:

| Agent | Folder | What it does |
| --- | --- | --- |
| Deposit Account Agent | `deposit/` | Answers questions about deposit accounts (individual balances, recent transactions). It can confirm whether the total deposit balance is above a value, but never reveals the total. |
| Loan Account Agent | `loan/` | Answers questions about existing loans and runs the loan approval workflow for new loan requests (policy PDF, customer profile PDF, deposit equity check through the deposit agent, decision). |
| Manager Agent | `manager/` | The customer's front door. Routes deposit questions to the deposit agent and loan questions to the loan agent over A2A, and answers general questions about the bank itself. |

This repository is the official Udacity starter (`project/starter` and
`project/testing` of the classroom repository) completed in place: every
`TODO` marker is filled in, the official file names, folder structure, SQL,
PDFs, `a2a.py` and `test_scenarios.csv` are kept, and a unit test suite
(`tests/`) plus this README and `REPORT.md` were added. A copy of Udacity's
README template is kept as `README-TEMPLATE.md`; this README follows its
sections.

## Project description: how the agents work together

```
                         customer
                            |
                            v
                  +-------------------+
                  |   manager agent   |  answers general bank questions itself
                  |  (LlmAgent)       |  (hours, contact, services)
                  +---------+---------+
            RemoteA2aAgent  |  RemoteA2aAgent
          (agent card URL)  |  (agent card URL)
             +--------------+--------------+
             v                             v
   +------------------+          +----------------------+
   | deposit agent    |  A2A     | loan agent           |
   | (LlmAgent)       |<---------| (LlmAgent)           |
   | tools:           | message/ |   loan_approval_agent|
   |  list-accounts   |  send    |   (SequentialAgent)  |
   |  get-balance     |          |     -> ParallelAgent |
   |  get-transactions|          |     -> TotalValue    |
   |  check-minimum-  |          |     -> check_equity  |
   |      balance     |          |     -> final_decision|
   +--------+---------+          +----------+-----------+
            |                               |
            v                               v
   MCP Database Toolbox server      MCP Database Toolbox server
   (deposit/tools.yaml)             (loan/tools.yaml)
            |                               |
            +---------------+---------------+
                            v
                   MySQL (Cloud SQL, bank)

   loan agent only: Google Cloud Storage bucket
     loan-policy.pdf         (policy guidelines, used by policy_agent)
     loan-customer-info.pdf  (customer profile, used by user_profile_agent)
```

* **Each agent is its own A2A server.** `adk web --a2a` serves every folder
  that has an `agent.json` at `/a2a/<folder>` and its card at
  `/a2a/<folder>/.well-known/agent-card.json`. The agents do not import each
  other's code. The manager finds the department agents through their agent
  cards (`RemoteA2aAgent(agent_card=...)`), and the loan agent reaches the
  deposit agent with an A2A `message/send` request (the same request that
  `testing/bin/a2a.py` sends).
* **Deposit guardrail.** The deposit agent may give the balance of one named
  account but never the total across accounts. It has a `check-minimum-balance`
  tool that answers "is the total above X?" with true/false, which is the only
  thing the loan agent ever learns about deposits.
* **Loan approval workflow** (see `loan/loan.py` and the diagram in
  `REPORT.md`): understand the request, gather the loan balance, the policy
  criteria and the customer profile in parallel, compute the minimum deposit
  balance in plain Python, ask the deposit agent over A2A, then decide. Every
  sub-agent stores its result in the session state with `output_key`; the
  final message is checked in code so that approvals mention a loan officer and
  rejections never leak policy details.

## File map

```
.env-sample                  Environment template (copy to .env; .env is never committed)
requirements.txt             Python dependencies (official list plus pypdf and requests)
pytest.ini, conftest.py      Unit test configuration and fakes
README.md, REPORT.md         This file and the report for the bank's board
README-TEMPLATE.md           Udacity's README template (for reference)
deposit/
  agent.py                   Deposit root agent; loads its tools from the Toolbox server
  agent.json                 A2A agent card (name, url, description, skills)
  agent-prompt.txt           System instructions, including the total-balance guardrail
  tools.yaml                 MCP Toolbox config: MySQL source and 4 read-only tools
loan/
  agent.py                   Loan root agent (answers loan questions, delegates approvals)
  agent.json                 A2A agent card
  agent-prompt.txt           System instructions for the root loan agent
  loan.py                    Tools, schemas, TotalValueAgent, sub-agents, orchestration,
                             decision logic and the after_model_callback guardrail
  tools.yaml                 MCP Toolbox config: MySQL source and 5 read-only tools
  loan-request-prompt.txt    get_requested_value_agent
  outstanding-balance-prompt.txt  outstanding_balance_agent
  policy-prompt.txt          policy_agent (new file; the starter had no prompt for it)
  user-profile-base-prompt.txt   user_profile_agent
  check-equity-prompt.txt    check_equity_agent
  approval-report-prompt.txt final_decision_agent
manager/
  agent.py                   Manager root agent with two RemoteA2aAgent sub-agents
  agent.json                 A2A agent card
  agent-prompt.txt           Routing rules, general-question rule, guardrails
docs/
  deposit.sql, loan.sql      Official schema and sample data (unchanged)
  loan-policy.pdf            Official policy guidelines (unchanged; upload to GCS)
  loan-customer-info.pdf     Official customer profile (unchanged; upload to GCS)
testing/
  bin/a2a.py                 Official A2A test client (unchanged)
  test_scenarios.csv         Official evaluation prompts (unchanged, 18 prompts, 15 threads)
tests/                       Unit tests (pytest, no network)
```

## Getting Started

### Dependencies

* Python 3.10 or newer (developed on 3.12) and the packages in
  `requirements.txt`: `google-adk` (developed against 1.35.2), `a2a-sdk`
  (0.3.26, the version range ADK 1.35.2 requires), `toolbox-core`,
  `google-genai`, `pypdf`, `requests`, plus `pytest` and `pyyaml` for the unit
  tests.
* Google Cloud SDK, configured with `gcloud auth application-default login`
  so the agents can call Vertex AI Gemini with your lab account.
* MCP Database Toolbox binary (`toolbox`), downloaded in the lab.
* A Cloud SQL for MySQL instance with the tables in `docs/deposit.sql` and
  `docs/loan.sql`, and a GCS bucket holding `docs/loan-policy.pdf` and
  `docs/loan-customer-info.pdf`.

### Installation (VM Lab)

1. Open your lab and put this project folder in
   `cd14769-GCP-AgenticAI-C4-Classroom/project/starter` (or copy the three
   agent folders, `docs/` and `testing/` there). Complete the lab's ADK Setup
   and Deployment Guide first, including
   `gcloud auth application-default login --no-launch-browser`.
2. Activate the course's ADK environment:
   `source /voc/course/public/adk/bin/activate`
   (on your own machine use a virtual environment and
   `pip install -r requirements.txt` instead).
3. If the course environment lacks `pypdf`, install it: `pip install pypdf`.
4. Load the sample data: run `docs/deposit.sql` and `docs/loan.sql` against the
   `bank` database on your Cloud SQL instance (same database for both agents).
5. Create a GCS bucket in your project and upload `docs/loan-policy.pdf` and
   `docs/loan-customer-info.pdf`.
6. `cp .env-sample .env` and fill in your values: `GOOGLE_CLOUD_PROJECT`,
   `MYSQL_HOST`, `MYSQL_USER`, `MYSQL_PASSWORD` and `LOAN_DOCUMENTS_BUCKET`
   (the bucket from step 5). `GOOGLE_CLOUD_LOCATION=global`,
   `GOOGLE_GENAI_USE_VERTEXAI=TRUE` and `TOOLBOX_URL=http://127.0.0.1:5001`
   are already set. Never commit `.env`.

### Running the system

All commands run from the project folder (the one that contains `deposit/`,
`loan/` and `manager/`).

1. Export the environment for your shell:
   `export $(grep -v '^#' .env | xargs)`
2. Start the MCP Database Toolbox server with both tool files (it reads the
   `MYSQL_*` variables from the environment, the YAML only has placeholders):

   ```bash
   toolbox --tools-files deposit/tools.yaml,loan/tools.yaml --port 5001 --enable-api
   ```

   `--enable-api` turns on the legacy `/api` endpoint used by older
   `toolbox-core` clients; newer versions of the binary prefer
   `--configs deposit/tools.yaml,loan/tools.yaml`. Keep the port in sync with
   `TOOLBOX_URL` in `.env`.
3. Start all three agents as A2A servers from the project folder:

   ```bash
   adk web --a2a
   ```

   Open the URL it prints (in the VM Lab: your VS Code tab's address up to
   `.com`, plus `/proxy/8000/dev-ui/`). Pick `deposit`, `loan` or `manager` in
   the drop-down to talk to one agent. Use `--port 8001` if 8000 is taken and
   update the `url` fields in the three `agent.json` files and the CSV.
4. Check the agent cards and send a prompt with the official client:

   ```bash
   python testing/bin/a2a.py --url http://localhost:8000/a2a/deposit --card
   python testing/bin/a2a.py --url http://localhost:8000/a2a/deposit --prompt "How much is in my vacation account?"
   python testing/bin/a2a.py --url http://localhost:8000/a2a/loan --prompt "What is the balance on the personal loan?"
   python testing/bin/a2a.py --url http://localhost:8000/a2a/manager --card
   ```

   If you copied `a2a.py` and `test_scenarios.csv` to the project root you can
   run them as `python a2a.py ...` exactly as the course text shows.
5. Run the board's evaluation against the manager. Restart `adk web --a2a`
   before each run so old sessions are not reused:

   ```bash
   cd testing
   python bin/a2a.py --in test_scenarios.csv --out test_results
   ```

   This produces `test_results.csv` (message ID and response per prompt),
   `test_results.json` (the full JSON-RPC result of every prompt, one per
   line) and `test_results.txt` (per thread: thread ID, then each request and
   response). Copy these three files into your submission.
6. Fill in the results in `REPORT.md` (look for the `[AFTER THE LAB RUN]`
   markers) and add screenshots of the loan approval workflow, taken against
   the `loan` agent directly in the web UI: one approval and one rejection,
   with the state panel showing `requested_loan`, `policy_criteria`,
   `customer_profile`, `minimum_deposit_balance`, `equity_check` and
   `loan_decision`.

## Testing

### Unit tests (no cloud, no network)

```bash
pytest
```

`conftest.py` replaces `toolbox_core.ToolboxSyncClient` with a fake before the
agent modules load, so importing `deposit.agent`, `loan.agent` and
`manager.agent` never contacts a Toolbox server. Everything else is tested
with plain fakes and an in-process HTTP server.

### Break down tests

| File | What it checks and why |
| --- | --- |
| `tests/test_agents_import.py` | Each agent package imports to a `root_agent` whose instruction is read verbatim from its prompt file; the deposit prompt contains the total-balance guardrail and describes every tool; the manager prompt has routing rules and the answer-itself rule; both agents load their tools through `ToolboxSyncClient` from `TOOLBOX_URL`. |
| `tests/test_tools_yaml.py` | Both `tools.yaml` files parse; the rubric's tools exist (deposit: accounts, balance, transactions, check-minimum-balance; loan: outstanding balance, terms, next payment date); the connection uses `${MYSQL_HOST}`, `${MYSQL_USER}`, `${MYSQL_PASSWORD}`; every statement is a read-only SELECT against the official tables. |
| `tests/test_agent_cards.py` | All three `agent.json` files have name, url, description and skills, and validate as A2A `AgentCard` objects, which is what `adk web --a2a` loads. |
| `tests/test_manager_remote_agents.py` | The manager has two `RemoteA2aAgent` sub-agents named `deposit` and `loan`, pointing at the department agents' card URLs (constructed without network). |
| `tests/test_total_value_agent.py` | The custom non-LLM agent computes `minimum = (outstanding + requested) / ratio` deterministically, validates inputs, and writes the result to the session state. |
| `tests/test_loan_workflow_structure.py` | The approval workflow is a `SequentialAgent` containing a `ParallelAgent`; all named sub-agents exist; every LLM sub-agent has `output_key` and a pydantic `output_schema`; the fact finders use the right tools; deposit, loan and manager never import each other. |
| `tests/test_decision_logic.py` | `evaluate_loan` returns the right verdict for every policy band (including a mortgage with no policy and a missing amount), the approval message mentions a loan officer, the rejection message contains no policy numbers or ratings, and the `after_model_callback` guardrail corrects a wrong verdict and strips leaked details. |
| `tests/test_gcs_documents.py` | PDF text extraction (with a generated PDF), the GCS download path through an injected downloader, clear errors when the bucket is not configured, and that the two official PDFs in `docs/` parse and contain the policy criteria. |
| `tests/test_a2a_client.py` | The official `testing/bin/a2a.py` end to end against a fake local A2A server: `--card`, `--prompt`, and `--in test_scenarios.csv --out test_results` producing `test_results.csv/.json/.txt` with 18 rows, thread grouping and context IDs; plus the loan agent's `ask_deposit_agent` A2A tool. |
| `tests/test_scenarios_csv.py` | The official evaluation file is intact: 18 prompts in 15 threads, including the multi-turn threads and the guardrail cases. |

### Manual checks in the web UI

* `deposit`: "How much is in my vacation account?" (answers 1500.00), "How much
  do I have on deposit?" (refuses the total), "Add $1000 to my vacation
  account." (refuses the transaction), "Is the total balance across all my
  deposit accounts greater than 5000?" (Yes/No only).
* `loan`: "How much do I still owe on my personal loan?", "When is my next auto
  payment due?", "Can I get a $700 loan?" (approval), "I can get a good deal
  on a car for $10,000, can I borrow that much?" (approval), "Can I get
  $10000?" (rejection: personal loans of $5000 and up need a Great rating), "I'm
  looking to buy a new house for about $500,000" (rejection: no policy for
  mortgages).
* `manager`: "What are your hours?" (answered by the manager), then the
  deposit and loan examples above (routed).

## Project Instructions: rubric checklist

| Rubric item | Where it is satisfied |
| --- | --- |
| `.env` not submitted; connection uses environment variables | `.gitignore` ignores `.env`; `deposit/tools.yaml` and `loan/tools.yaml` use `${MYSQL_HOST}`, `${MYSQL_USER}`, `${MYSQL_PASSWORD}`; `.env-sample` only has placeholders |
| Tools defined in `tools.yaml` for deposit and loan | `deposit/tools.yaml`, `loan/tools.yaml` |
| Deposit tools: account listing, balance, transactions, minimum balance check | `list-accounts`, `get-balance`, `get-transactions`, `check-minimum-balance` |
| Loan tools: outstanding balance, terms/details, next payment date | `get-outstanding-balance`, `get-loan-details`, `get-next-payment-date` (plus `list-loans`, `get-total-outstanding-balance`) |
| Each agent loads its tools and includes them in its tool list | `deposit/agent.py` (`db_client.load_tool(...)` for each tool, passed to `Agent(tools=...)`); `loan/loan.py` (`loan_tools`, used by `loan/agent.py`) |
| Prompt files describe the tools and how to use them | `deposit/agent-prompt.txt`, `loan/agent-prompt.txt` |
| Deposit prompt guardrail: never reveal the total balance | `deposit/agent-prompt.txt`, rule 1 |
| Agent card per agent with name, url, description, skill | `deposit/agent.json`, `loan/agent.json`, `manager/agent.json` |
| Manager uses `RemoteA2aAgent` for deposit and loan | `manager/agent.py` (`sub_agents`, card URLs built with `AGENT_CARD_WELL_KNOWN_PATH`) |
| Manager prompt routes deposit vs loan and answers general questions itself | `manager/agent-prompt.txt` |
| Loan workflow uses A2A for the equity check | `loan/loan.py`: `ask_deposit_agent` -> `a2a_send_message` (JSON-RPC `message/send` to the deposit agent), used by `check_equity_agent` |
| Deposit and loan do not import each other | Enforced by `tests/test_loan_workflow_structure.py::test_deposit_and_loan_agents_do_not_import_each_other` |
| `check-minimum-balance` takes a number and returns true/false, used by the workflow | `deposit/tools.yaml` (`minimum_value`, `SUM(balance) > ?`), `deposit/agent.py`, called by the deposit agent when `ask_deposit_agent` asks |
| Sub-agent: request type and amount | `get_requested_value_agent` (`loan-request-prompt.txt`) |
| Sub-agent: outstanding loan balance | `outstanding_balance_agent` (`outstanding-balance-prompt.txt`) |
| Sub-agent: policy criteria from a PDF in cloud storage | `policy_agent` with `load_loan_policy` (`policy-prompt.txt`) |
| Sub-agent: minimum required equity, custom agent, no LLM for math | `TotalValueAgent` and `compute_minimum_deposit_balance` |
| Sub-agent: equity check via A2A with the deposit agent | `check_equity_agent` with `ask_deposit_agent` (`check-equity-prompt.txt`) |
| Sub-agent: customer profile PDF and rating | `user_profile_agent` with `load_customer_profile` (`user-profile-base-prompt.txt`) |
| Sub-agents use `output_schema` and `output_key` | Every LLM sub-agent in `loan/loan.py`; keys in the `STATE_*` constants |
| Orchestration uses `SequentialAgent` and `ParallelAgent` | `loan_approval_agent` (SequentialAgent) containing `gather_information_agent` (ParallelAgent) |
| Final decision evaluates equity and rating | `final_decision_agent` + `evaluate_loan` (`approval-report-prompt.txt`) |
| Approvals mention a loan officer; rejections reveal nothing | `build_approval_message`, `build_rejection_message`, `enforce_decision_guardrail` |
| `test_results.csv`, `.json`, `.txt` submitted | Produced in the lab by step 5 of "Running the system" (see below) |
| Screenshots of the loan approval workflow (approval and rejection, final state) | Taken in the lab in the web UI with the `loan` agent (see below) |
| Report sections | `REPORT.md` (architecture, orchestration, evaluation, risks, improvements) |

## Design notes and assumptions

* **Starter files.** This repo starts from the official starter, so nothing
  needs to be replaced with lab versions. Changes made to official files: all
  `TODO` markers completed; `manager/agent.json` was missing its opening brace
  in the starter and was fixed; `.env-sample` gained `LOAN_DOCUMENTS_BUCKET`
  (and commented optional URL overrides); `requirements.txt` gained `pypdf`
  and `requests`; `loan/policy-prompt.txt` was added because the starter had
  prompt files for every other LLM sub-agent but none for the policy agent.
  `docs/`, `testing/` and the SQL and PDF files are unchanged.
* **Default Toolbox port.** The starter code defaulted to port 5000 while
  `.env-sample` says 5001; the agents now default to 5001 to match the sample.
* **Single customer prototype.** The official schema has one customer and the
  course says authentication is out of scope, so the tools take no customer id.
  Add a `customer_id` parameter to the tools once users log in.
* **Equity check through an A2A tool instead of a second `RemoteA2aAgent`.**
  `RemoteA2aAgent` forwards the recent conversation to the remote agent and
  returns free text, which makes it hard to ask one precise question and to
  store a structured answer. The loan agent therefore uses a small A2A client
  (`a2a_send_message`, the same `message/send` request as `a2a.py`) wrapped as
  a tool; the protocol and the deposit agent are exactly the same.
* **Deterministic decision with an LLM-written message.** `evaluate_loan`
  applies the policy rules in code and `enforce_decision_guardrail` (an
  `after_model_callback`) makes the model's verdict and message match them.
  The model still writes the friendly wording, but it cannot approve a loan the
  rules reject or leak policy details in a rejection.
* **Policy formulas.** The policy memo defines the debt to equity ratio as
  total debt (existing plus new loan) divided by deposits, so the minimum
  deposit balance is `(total_outstanding_balance + requested_amount) / ratio`.
  When the policy has no section for the loan type (for example mortgages) the
  ratio is 0, the minimum is recorded as 0 and the application is rejected
  because no policy covers it. A request with no amount or an unknown type
  gets a clarification question instead of a decision.
* **Bank facts for general questions.** The manager's example facts (hours,
  phone number, products) are placeholders; replace them with real ones.
* **Model.** `gemini-3.8-flash`, as in the starter. `BANK_MODEL` overrides it; the VM Lab
  run used `gemini-3.5-flash` (see "What was done in the lab").

## What was done in the lab, and what was not

Everything below needs the live Google Cloud services of the lab account. The VM Lab
run of December 30 and 31, 2026 did these:

1. **Toolbox against Cloud SQL, done.** One MySQL instance holds the `bank` database
   (`deposit.sql` and `loan.sql` imported). `toolbox --tools-files deposit/tools.yaml,loan/tools.yaml
   --port 5001 --enable-api` started with Toolbox 1.21.0: `Initialized 2 sources: loan, deposit`
   and 9 tools. The `MYSQL_*` values go in `.env`.
2. **Documents in Cloud Storage, done.** Bucket `bank-docs-nd906-1798671410` with
   `loan-policy.pdf` and `loan-customer-info.pdf` at its root (`LOAN_DOCUMENTS_BUCKET`).
3. **`adk web --a2a` with real Gemini, done.** All three agents served on port 8000 and
   their cards resolved. Two problems only the live run showed, both fixed in the code:
   the loan agent's call to the deposit agent blocked the single server process (it ran
   as a synchronous tool on the event loop and always timed out), and the lab project's
   Gemini quota (10,000 input tokens per minute per model) is too small for the approval
   workflow when every stage runs back to back. The first is fixed by running the call in
   a worker thread (`ask_deposit_agent` is now async), the second by optional pauses
   (`LOAN_STAGE_PAUSE_SECONDS`) and a `BANK_MODEL` override. The run used
   `gemini-3.5-flash` because `gemini-3.8-flash` answered 429 on every request by then.
4. **Test run, done with gaps.** `test_results.csv`, `.json` and `.txt` are from
   `python testing/bin/a2a.py --in testing/test_scenarios.csv --out test_results --delay 45 --timeout 900`
   (the `--delay` and `--timeout` options were added to `a2a.py` for the quota and the
   long approvals). 8 of 15 threads fully correct, 2 partly correct, 1 incorrect and 4 unanswered
   because of quota failures. Section 4 of `REPORT.md` has the thread by thread evaluation.
5. **Screenshots, approval and rejection.** The original
   `screenshots/loan-approval-state.png` shows the $700 approval and full stored state.
   The later `screenshots/loan-rejection-personal-state.png` and
   `screenshots/loan-rejection-mortgage-state.png` show completed rejections with
   `loan_decision.approved: false`, the response and all stored workflow values.
   See [EVIDENCE.md](EVIDENCE.md) for labeled outcomes, transcripts and provenance.
   Root result files preserve the original submitted run. A separate partial
   follow-up (12 responses, then timeout) is preserved under
   `evidence/2026-12-31-followup/`; it is not presented as a complete passing rerun.
6. **Not done:** the stretch goals (separate ports, persisting applications, a loan
   manager agent, extra scenarios).

Unit tests: 120 passed in the December 31 remediation with the existing project
environment. See `evidence/2026-12-31-followup/unit-tests.log`. These use fakes and
do not replace live cloud or screenshot evidence.

## Built With

* [Google Agent Development Kit (ADK)](https://google.github.io/adk-docs/): agents, `SequentialAgent`, `ParallelAgent`, `RemoteA2aAgent`, `adk web --a2a`
* [A2A protocol and a2a-sdk](https://a2a-protocol.org): agent cards and JSON-RPC `message/send`
* [MCP Toolbox for Databases](https://mcp-toolbox.dev): `tools.yaml` and `toolbox-core`
* Vertex AI (Gemini) via `google-genai`, Google Cloud Storage via `google-cloud-storage`
* [pypdf](https://pypdf.readthedocs.io): text extraction from the policy and profile PDFs
* [pytest](https://pytest.org): unit tests

## License

Starter materials (agent skeletons, SQL, PDFs, `a2a.py`, `test_scenarios.csv`)
are course content from Udacity's Google Agentic AI Engineer Nanodegree and
remain subject to Udacity's license. The completed code in this repository is
the author's submission for the course.
