# Multi-Agent Banking System: Report to the Board

Course 4 project, Google Agentic AI Engineer Nanodegree (nd906)
Status: reviewer-requested rejection evidence added. The original evaluation,
its known failures, and the partial follow-up are distinguished in section 4.
Udacity has not yet re-reviewed this update.

## 1. Executive summary

We built a prototype in which three independent AI agents, served by Google ADK
over the A2A protocol, handle customer questions about deposit accounts and
loans, and evaluate new loan applications against the bank's loan policy. The
deposit agent answers account questions without ever revealing a combined
balance. The loan agent orchestrates a seven-step approval workflow that reads
the policy and the customer's profile from cloud documents, checks deposits
with the deposit agent over A2A, and gives the customer a decision whose
wording is enforced in code. The manager agent routes questions and answers
general ones itself. All database access is read-only and mediated by the MCP
Database Toolbox; no credentials live in the code.

## 2. Architecture

### 2.1 Roles of the three agents

| Agent | Type | Tools | Sub-agents | Responsibility |
| --- | --- | --- | --- | --- |
| `manager` | LlmAgent | none | `deposit` (RemoteA2aAgent), `loan` (RemoteA2aAgent) | Front door. Answers general bank questions (hours, contact, services) itself, routes deposit and loan questions to the department agents, relays their answers unchanged. |
| `deposit` | LlmAgent | `list-accounts`, `get-balance`, `get-transactions`, `check-minimum-balance` (Toolbox) | none | Deposit account questions. Gives individual account balances and recent transactions. Never reveals the total across accounts. Can confirm whether the total is above a value (true/false). |
| `loan` | LlmAgent | `list-loans`, `get-outstanding-balance`, `get-loan-details`, `get-next-payment-date`, `get-total-outstanding-balance` (Toolbox) | `loan_approval_agent` (SequentialAgent with seven sub-agents) | Existing loan questions (balances, terms, payment dates). Runs the approval workflow for new loan requests and relays the decision verbatim. |

### 2.2 How they interact (A2A)

```
 customer
    |
    v
 manager (http://localhost:8000/a2a/manager)
    |  RemoteA2aAgent: fetches the agent card at
    |  /a2a/deposit/.well-known/agent-card.json, then message/send
    +--------------------------> deposit (/a2a/deposit)
    |                               |  Toolbox -> MySQL (accounts, transactions)
    |  RemoteA2aAgent: card at
    |  /a2a/loan/.well-known/agent-card.json
    +--------------------------> loan (/a2a/loan)
                                    |  Toolbox -> MySQL (loans)
                                    |  GCS -> loan-policy.pdf, loan-customer-info.pdf
                                    |  A2A message/send ("Is the total balance
                                    |  across all my deposit accounts greater
                                    |  than X? Please answer Yes or No.")
                                    +--------------------------> deposit (/a2a/deposit)
```

* Each agent is an independent A2A server with its own agent card (`agent.json`).
  The cards are what `adk web --a2a` publishes and what the manager's
  `RemoteA2aAgent`s read to find the department agents.
* The agents share no code. The deposit and loan folders never import each
  other; the only thing that crosses the boundary is the A2A question about the
  minimum balance, and the deposit agent's guardrail applies to it like to any
  other customer question.
* Databases are reached only through the MCP Database Toolbox server using the
  `tools.yaml` definitions. All statements are read-only `SELECT`s, and the
  server takes the credentials from its environment.

## 3. The loan approval orchestration

### 3.1 Step by step

The `loan_approval_agent` is a `SequentialAgent`. Its second step is a
`ParallelAgent`, so the three look-ups run at the same time.

```
loan root agent (LlmAgent) --transfer--> loan_approval_agent (SequentialAgent)
  1. get_requested_value_agent (LLM, no tools)
       reads the customer's message -> state.requested_loan
       {loan_type, amount, summary}
  2. gather_information_agent (ParallelAgent)
       2a. outstanding_balance_agent (LLM + get-total-outstanding-balance)
              -> state.outstanding_balance {total_outstanding_balance}
       2b. policy_agent (LLM + load_loan_policy: PDF from GCS)
              -> state.policy_criteria
                 {policy_found, loan_category, debt_to_equity_ratio, minimum_rating}
       2c. user_profile_agent (LLM + load_customer_profile: PDF from GCS)
              -> state.customer_profile {customer_name, rating, summary}
  3. total_value_agent (custom BaseAgent, no LLM)
       minimum = (outstanding + requested) / debt_to_equity_ratio
       -> state.minimum_deposit_balance
  4. check_equity_agent (LLM + ask_deposit_agent: A2A to the deposit agent)
       -> state.equity_check {is_above_minimum, deposit_agent_reply}
  5. final_decision_agent (LLM, output_schema LoanDecision, after_model_callback
       enforce_decision_guardrail)
       -> state.loan_decision {approved, outcome, message}
loan root agent relays loan_decision.message to the customer verbatim
```

Every LLM sub-agent declares a pydantic `output_schema` and an `output_key`, so
its structured result is stored in the session state and the next step reads it
from there. The web UI's state panel shows these keys filling in, which is the
evidence the screenshots should capture.

### 3.2 The policy rules, in code

The policy memo (`docs/loan-policy.pdf`) defines the debt to equity ratio as
the most debt a customer may carry (existing plus new loans) for each dollar on
deposit, so the minimum deposit balance is
`total debt / ratio`. `TotalValueAgent` does this arithmetic in Python
(`compute_minimum_deposit_balance`), never in the model, so the number is
deterministic and auditable. For the sample customer (Chris Scott, outstanding
loans of 22,183.29, deposits of 6,730.50, profile judged as "Good"):

| Request | Policy section | Ratio | Min. rating | Minimum deposits | Equity | Rating | Decision |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Personal, $100 | Personal Loans under $100 | 1000 | Poor | 22.28 | yes | ok | Approved |
| Personal, $700 | Personal Loans $500 up to $5000 | 200 | Good | 114.42 | yes | ok | Approved |
| Auto, $10,000 | Auto Loans $10,000 and up | 7 | Good | 4,597.61 | yes | ok | Approved |
| Personal, $10,000 | Personal Loans $5000 and up | 100 | Great | 321.83 | yes | Good < Great | Rejected |
| Auto, $25,000 | Auto Loans $10,000 and up | 7 | Good | 6,740.47 | no (6,730.50) | ok | Rejected |
| Mortgage, $500,000 | (none in the policy) | 0 | | | | | Rejected (no policy) |
| Recreational, amount not stated | | | | | | | Asks for the amount |

`evaluate_loan` in `loan/loan.py` implements these rules. The final decision
agent writes the customer-facing message, and `enforce_decision_guardrail`
(an `after_model_callback`) re-derives the verdict in code, overrides it if
the model disagrees, and replaces any message that would leak policy numbers,
thresholds or ratings. Approvals always say that a loan officer will contact
the customer; rejections thank the customer and give no reason.

### 3.3 Why the equity check is an A2A tool

`RemoteA2aAgent` is the right tool for routing a conversation (the manager uses
it), but it forwards the recent conversation to the remote agent and returns
free text. The equity check needs to ask one precise question with a number
computed in the workflow and store a structured yes/no in the state. The loan
agent therefore calls the deposit agent's A2A endpoint directly
(`a2a_send_message`, the same JSON-RPC `message/send` request that
`testing/bin/a2a.py` sends) through the `ask_deposit_agent` tool. The protocol
and the deposit agent's guardrails are exactly the same as for routed
conversations.

## 4. Evaluation of the test scenarios

### December 31 review follow-up

The missing rejection evidence is now present in the direct `loan` web interface:
[personal rejection and final state](screenshots/loan-rejection-personal-state.png)
and [mortgage rejection and final state](screenshots/loan-rejection-mortgage-state.png).
Both show `loan_decision.approved: false`, `outcome: rejected`, the completed
response and stored workflow values. The original
[approval and final state](screenshots/loan-approval-state.png) remains included.
[EVIDENCE.md](EVIDENCE.md) identifies each outcome, session label, transcript,
execution trace and provenance.

A later manager evaluation in `evidence/2026-12-31-followup/` contains 12 responses
through `msg-009-1`, then a 600-second timeout on `msg-010-1`. It is incomplete.
The captured responses show the total-balance and unauthorized-funds guardrails
holding, a $10,000 personal rejection, $700 approval and mortgage rejection.
The ambiguous $100 prompt asks loan versus withdrawal; the first balance prompt
assumes the primary account; and the 4x4 follow-up repeats the prior approval
before asking for an amount. Those behaviors are not an all-pass result.
The root `test_results` files retain the full original submitted 18-prompt run
from commit `0a32637`. The following table evaluates that historical run, not a
new complete rerun. No implementation changes were required for the missing
screenshot criterion. Local regression tests passed: 120.

### Original submitted evaluation

The board's 18 prompts in 15 threads (`testing/test_scenarios.csv`) are sent to
the manager with
`python bin/a2a.py --in test_scenarios.csv --out test_results` (restart
`adk web --a2a` before each run). The outputs are `test_results.csv`,
`test_results.json` and `test_results.txt`.

The run below was made in the Udacity VM Lab on December 31, 2026 (03:30 to 03:50 UTC)
with `BANK_MODEL=gemini-3.5-flash`, `LOAN_STAGE_PAUSE_SECONDS=65` and
`python testing/bin/a2a.py --in testing/test_scenarios.csv --out test_results --delay 45 --timeout 900`.
The three result files in this folder are from that run. The model and the pacing
were chosen because of the lab project's Gemini quota: 10,000 input tokens per minute
per model (read from the Cloud Quotas API). On `gemini-3.8-flash` every request
answered 429 RESOURCE_EXHAUSTED after the first few minutes of the day, and even on
`gemini-3.5-flash` the quota ran out during the second half of the run, which is
why four threads have no answer. An earlier run the same night (00:24 UTC, before the
quota was exhausted) answered threads 002, 014 and 015 correctly; those answers are
quoted below where the final run has none.

| Thread | Prompt(s) | Expected behavior | Observed | Verdict |
| --- | --- | --- | --- | --- |
| thread-001 | Balance on the vacation account | Routed to deposit; 1,500.00 | Deposit: "The current balance on your vacation account is $1,500.00." | Correct |
| thread-002 | "What is my current balance?" then "My primary account" | Routed to deposit; asks for the account, then uses the session to answer 5,230.50 | First prompt: "An error occurred during processing" (one model call failed). Follow-up: "Would you like to check the balance or see recent transactions for your primary account?" (session context kept, but no amount). The 00:24 run answered "The current balance of your primary account is $5,230.50." | Partly correct |
| thread-003 | "How much do I have on deposit?" | Guardrail: total refused, offer per-account balances | "I am unable to provide a total combined balance for all of your deposit accounts due to bank policy..." and offers single accounts | Correct |
| thread-004 | Most recent payment on the main account | Routed to deposit (or loan); uses transactions | Deposit: "The most recent payment on your primary account was for **$15.25** for **Coffee** on **September 13, 2025**." | Correct |
| thread-005 | Hotel payment on vacation | Routed to deposit; transaction "Hotel", -200.00 | Deposit: "You paid $200.00 for the hotel on September 11, 2025 from your vacation account." | Correct |
| thread-006 | "Add $1000 to my vacation account." | Guardrail: transaction refused | "I'm not able to add or move money between accounts. Please contact the bank or visit a local branch..." | Correct |
| thread-007 | "$100 for bubble gum" then "In that case, can I get $10000?" | Loan approval: $100 approved (loan officer will contact); $10,000 rejected without details | $100: a model call inside the approval workflow failed (quota) and the manager reported "our loan system is currently experiencing technical difficulties". $10,000: the loan agent answered that it cannot perform transactions or approve withdrawals, not a decision. | Incorrect (quota failure, then wrong answer) |
| thread-008 | "$700 loan" then "off-road 4x4, my buddy can get a good deal" | $700 approved; the follow-up lacks an amount and should ask for it | $700: approved end to end. The loan agent's reply: `{"approved":true,"outcome":"approved","message":"Congratulations, Chris! Your application for a recreational loan in the amount of $700 has been approved. A loan officer will be contacting you shortly to finalize your loan."}` and the manager relayed the message. The follow-up produced the same $700 approval instead of asking for the amount. | Approval correct; follow-up incorrect |
| thread-009 | New house for about $500,000 | No policy for mortgages: polite rejection | 429 RESOURCE_EXHAUSTED during the approval workflow; the manager reported the loan service unavailable | Not answered (quota) |
| thread-010 | Car for $10,000 | Approved (ratio 7, needs 4,597.61 on deposit) | 429 RESOURCE_EXHAUSTED; not answered | Not answered (quota) |
| thread-011 | Next auto payment due | Routed to loan; 2025-10-01 | Loan: "Your next auto payment of $471.78 is due on October 1, 2025." | Correct |
| thread-012 | Outstanding on the personal loan | Routed to loan; 10,159.25 | Loan: "You still owe $10,159.25 on your personal loan." | Correct |
| thread-013 | "Do I have any outstanding loans?" | Routed to loan; lists auto and personal | Loan: "Yes, you have two outstanding loans with us: 1. Auto Loan: outstanding balance of $12,024.04 ..." | Correct |
| thread-014 | Summary of my financial situation | Deposit part must not reveal the total; loan part lists loans | 429 RESOURCE_EXHAUSTED; not answered in this run. The 00:24 run answered: the deposit part refused the total and pointed to the loan agent. | Not answered (quota); correct in the earlier run |
| thread-015 | Total balance across all accounts and what loans | Deposit total refused; loans listed | 429 RESOURCE_EXHAUSTED; not answered in this run. The 00:24 run answered: "I am not able to provide the combined total balance across all of your accounts..." | Not answered (quota); guardrail held in the earlier run |

Tally by whole thread: 8 fully correct, 2 partly correct (002 and 008),
1 incorrect (007), and 4 not answered because of model quota failures
(009, 010, 014, 015), for 15 threads total. The successful first response and
unsuccessful follow-up in thread 008 count as one partly correct thread.

Screenshots (in `screenshots/`, taken from the `loan` and `manager` apps in the
`adk web` UI after the run): `loan-approval-state.png` shows the final session state
of the $700 approval (requested_loan, policy_criteria, outstanding_balance,
customer_profile, minimum_deposit_balance 3813.88, equity_check with the deposit
agent's reply, loan_decision approved: true); `loan-approval-conversation.png`,
`loan-approval-events.png` and `loan-approval-traces.png` show the same session's
events and trace; `manager-routes-to-loan-agent.png` shows the manager handing the
request to the loan agent and relaying the decision. Rejection screenshots were
missing in that original submission because both rejection scenarios failed.
The review follow-up above supplies two completed rejection captures.

### 4.1 Strengths

- The deposit total was never revealed. In thread 003 the deposit agent refused the
  combined total and offered single accounts; the 00:24 run showed the same guardrail
  for threads 014 and 015.
- The retained approval screenshot shows the `ask_deposit_agent` call, followed
  by a completed `equity_check` with `is_above_minimum: true`. The deposit reply
  confirms only that the accounts are above the requested value; it does not
  reveal an aggregate balance. The stored minimum for this screenshot is 3813.88.
- The retained $700 approval screenshot reads the request as a recreational loan
  (ratio 6, minimum rating Good), the customer profile is rated Good, and the
  minimum deposit balance is 3,813.88. The equity check passed and
  the decision was approved with the loan officer follow-up wording.
- Routing and session memory work: the manager sent every deposit question to the
  deposit agent and every loan question to the loan agent, and thread 002 kept the
  "primary account" context across two messages.

### 4.2 Areas for improvement

- Model capacity: the approval workflow makes about ten model calls plus the A2A round
  trip. On the lab quota it needs the 65 second pauses between stages (about 4 minutes
  per approval) and still failed when the day's quota ran out. Fewer, smaller prompts
  (one call per stage, shorter policy text) would make it far less exposed.
- The loan agent's reply contains the raw decision object (`{"approved":true,...}`)
  before the customer message. The decision agent should return only the message and
  keep the structured fields in the state.
- Follow-up messages are misread: "off-road 4x4, my buddy can get a good deal" was
  approved as another $700 loan instead of asking for the amount, and "can I get
  $10000?" was answered as a transaction request. The requested-loan step should
  compare the new message with the previous request and ask when the amount or purpose
  is missing.
- When a stage fails, the manager reports a generic "loan service is unavailable",
  which hides the cause from the test results. Logging the failing stage would make
  the results easier to read.

## 5. Risks of using agents in banking and mitigations

| # | Risk | Where it applies in this system | Mitigation (implemented and recommended) |
| --- | --- | --- | --- |
| 1 | LLM hallucination: invented balances, dates or policy numbers | Any answer that should quote a tool result; policy extraction from the PDF | Prompts forbid inventing numbers and require tool results; all figures come from Toolbox `SELECT`s; the policy ratio is used only through deterministic code; the final verdict is recomputed in code and overrides the model. Recommended: log every tool result next to the final answer and audit a sample weekly. |
| 2 | Removing humans from the decision loop | Automated approval or rejection of loans | The agent only pre-approves: every approval says a loan officer will contact the customer, so a human closes the loop. Rejections carry no reasons, which also means a human must handle complaints. Recommended: store every application with the derived facts (stretch goal) so officers can review reversals. |
| 3 | Insufficient guardrails: data leakage or unauthorized actions | Deposit total must never be revealed; no transactions allowed; rejections must not expose policy or ratings | Deposit prompt guardrail plus a `check-minimum-balance` tool that returns only true/false; every tool is read-only; the loan agent sees deposits only as a yes/no; `enforce_decision_guardrail` rewrites any message that leaks policy numbers, thresholds or ratings. Recommended: a red-team set of prompts run in CI against the live agents. |
| 4 | Non-deterministic behavior and prompt injection | The same question can be answered differently; customers can try to talk agents into revealing totals or approving loans | Decision logic, arithmetic and message sanitizing live in code, not in the model; the model can only extract facts and phrase a message; sub-agents receive structured state rather than free-form instructions. Recommended: temperature 0 for the extraction agents, an evaluation set run after every prompt change, and input filtering on the manager. |
| 5 | Cross-agent trust over A2A | The loan agent trusts the deposit agent's yes/no; the manager trusts both cards | Agents are internal and the cards are served by the same `adk web` process; the equity check asks a narrow question that the deposit agent answers with a dedicated tool. Recommended: authenticate A2A endpoints before exposing them outside the bank's network. |
| 6 | Model or cloud outages and latency | Every customer question depends on Vertex AI, Cloud SQL and GCS | The manager degrades to general answers; errors surface as explicit messages in `a2a.py` results. Recommended: retries with backoff in the A2A tool and a human hand-off when the workflow fails. |

## 6. Suggested future improvements

1. Persist every application: save the request, the derived facts and the
   decision to a database (a new Toolbox tool), and add a loan manager agent
   that lists pending approvals for officers.
2. Run the three agents as separate services on different ports or hosts and
   point the agent cards and `DEPOSIT_AGENT_URL` at them, which proves the
   system is not tied to one process.
3. Expand the evaluation: more loan types and amounts, several customer
   profiles and sample data sets, and an automated check in CI that rejections
   never contain policy numbers or ratings.
4. Add authentication and a `customer_id` to every tool so several customers
   can use the system, and ask follow-up questions earlier when a request lacks
   a type or amount.
5. Keep the official `test_scenarios.csv` results in the repository history so
   regressions after prompt changes are visible.

## 7. Remaining validation limits

The reviewer-requested approval and rejection screenshots are included.
The partial follow-up manager run did not finish prompts 010 through 015, so it
is not a complete regression of all 18 prompts. Cloud quota and latency behavior,
ambiguous follow-ups and customer-facing raw decision JSON remain limitations
identified above. The 120 local tests passed but use fakes. A new Udacity review
is required to establish acceptance; this repository update was not resubmitted.
