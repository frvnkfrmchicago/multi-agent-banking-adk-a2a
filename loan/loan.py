"""Loan account tools and the loan approval workflow for Example National Bank.

This module is imported by ``loan/agent.py``. Everything the Loan Agent needs
lives in this folder on purpose: the loan agent must not import code from the
deposit or manager folders. Cross-agent collaboration (asking the Deposit
Account Agent whether total deposits are above a minimum) happens over the A2A
protocol only.

Contents
--------
1. Database tools loaded from the MCP Database Toolbox server (``tools.yaml``).
2. Tools that load the policy and customer profile PDFs from Google Cloud
   Storage, and a tool that talks to the Deposit Account Agent over A2A.
3. Pydantic ``output_schema`` models and the session ``state`` keys the
   sub-agents use to hand results to each other.
4. ``TotalValueAgent``: a custom, non-LLM agent that computes the minimum
   deposit balance required for the requested loan (the math is done in code,
   never by a model).
5. The LLM sub-agents of the approval workflow and the orchestration that ties
   them together (a ``SequentialAgent`` that contains a ``ParallelAgent``).
6. Deterministic decision logic plus an ``after_model_callback`` guardrail that
   makes sure approvals mention a loan officer and rejections never leak policy
   details, thresholds or customer ratings.
"""

import asyncio
import io
import json
import logging
import os
import re
import uuid
from typing import Any, AsyncGenerator, Optional

import requests
from pydantic import BaseModel, Field

from google.adk.agents import (
    BaseAgent,
    InvocationContext,
    LlmAgent,
    ParallelAgent,
    SequentialAgent,
)
from google.adk.agents.callback_context import CallbackContext
from google.adk.events import Event, EventActions
from google.adk.models import LlmResponse
from google.genai.types import Content, Part
from toolbox_core import ToolboxSyncClient

# Use the Gemini 3.8 Flash model since it performs quickly
# and handles the processing well.
# BANK_MODEL lets the lab override the model without editing the code. The VM Lab run
# used BANK_MODEL=gemini-3.5-flash-lite: the lab project's per-minute input-token
# quota for gemini-3.8-flash was too low for the approval workflow and answered 429.
model = os.environ.get("BANK_MODEL", "gemini-3.8-flash")

logger = logging.getLogger(__name__)


def load_instructions(prompt_file: str) -> str:
  """Reads a prompt file that lives next to this module and returns its text."""
  script_dir = os.path.dirname(os.path.abspath(__file__))
  instruction_file_path = os.path.join(script_dir, prompt_file)
  with open(instruction_file_path, "r") as f:
    return f.read()


# ---------------------------------------------------------------------------
# 1. Database tools (MCP Database Toolbox server, defined in tools.yaml)
# ---------------------------------------------------------------------------
# The Toolbox server must already be running (see README.md). It holds the
# database credentials; this agent only needs the server's URL, which comes from
# the environment (TOOLBOX_URL in .env-sample, default port 5001).
toolbox_url = os.environ.get("TOOLBOX_URL", "http://127.0.0.1:5001")
print(f"Connecting to Toolbox at {toolbox_url}")
db_client = ToolboxSyncClient(toolbox_url)

list_loans_tool = db_client.load_tool("list-loans")
get_outstanding_balance_tool = db_client.load_tool("get-outstanding-balance")
get_loan_details_tool = db_client.load_tool("get-loan-details")
get_next_payment_date_tool = db_client.load_tool("get-next-payment-date")
get_total_outstanding_balance_tool = db_client.load_tool(
    "get-total-outstanding-balance"
)

# The tools of the root loan agent (loan/agent.py imports this list).
loan_tools = [
    # All loans of the customer (type, amounts, payment, next payment date).
    list_loans_tool,
    # Outstanding balance of one named loan account, e.g. "auto" or "personal".
    get_outstanding_balance_tool,
    # Terms and details of one named loan account.
    get_loan_details_tool,
    # Next payment date of one named loan account.
    get_next_payment_date_tool,
    # Total outstanding balance across all loans (also used by the approval
    # workflow's outstanding_balance_agent).
    get_total_outstanding_balance_tool,
]


# ---------------------------------------------------------------------------
# 2. Document tools (Google Cloud Storage) and the A2A tool for the deposit agent
# ---------------------------------------------------------------------------
# The two PDFs in docs/ must be uploaded to a GCS bucket in your project. Set
# LOAN_DOCUMENTS_BUCKET in .env to that bucket's name. The blob names can be
# overridden if you stored the files under different names.
LOAN_DOCUMENTS_BUCKET = os.environ.get("LOAN_DOCUMENTS_BUCKET", "")
LOAN_POLICY_BLOB_NAME = os.environ.get("LOAN_POLICY_BLOB", "loan-policy.pdf")
LOAN_CUSTOMER_INFO_BLOB_NAME = os.environ.get(
    "LOAN_CUSTOMER_INFO_BLOB", "loan-customer-info.pdf"
)

# A2A endpoint of the Deposit Account Agent. With ``adk web --a2a`` every agent
# folder that has an agent.json is served at /a2a/<folder>, so the default below
# points at the deposit agent on the default port. Override it with
# DEPOSIT_AGENT_URL if you run the agents on another host or port.
DEPOSIT_AGENT_URL = os.environ.get("DEPOSIT_AGENT_URL", "http://localhost:8000/a2a/deposit")
A2A_REQUEST_TIMEOUT_SECONDS = 300.0


def _download_blob_as_bytes(bucket: str, blob_name: str) -> bytes:
  """Downloads ``blob_name`` from ``bucket`` using the Google Cloud Storage client.

  The client authenticates through Application Default Credentials, which is
  what ``gcloud auth application-default login`` sets up in the lab.
  """
  # Imported lazily so that unit tests can replace this function without the
  # Google Cloud client libraries making any network calls.
  from google.cloud import storage

  client = storage.Client()
  return client.bucket(bucket).blob(blob_name).download_as_bytes()


def extract_text_from_pdf(pdf_bytes: bytes) -> str:
  """Extracts the plain text of every page of an in-memory PDF document."""
  from pypdf import PdfReader

  reader = PdfReader(io.BytesIO(pdf_bytes))
  return "\n".join((page.extract_text() or "") for page in reader.pages)


def load_pdf_text_from_gcs(
    bucket: str, blob_name: str, downloader=None
) -> str:
  """Loads a PDF from Google Cloud Storage and returns its text.

  Args:
    bucket: The GCS bucket that holds the document.
    blob_name: The file name of the PDF inside the bucket.
    downloader: Optional function with signature ``(bucket, blob_name) -> bytes``.
      Defaults to ``_download_blob_as_bytes``; tests pass a fake.
  """
  downloader = downloader or _download_blob_as_bytes
  pdf_bytes = downloader(bucket, blob_name)
  return extract_text_from_pdf(pdf_bytes)


def load_loan_policy() -> str:
  """Loads the bank's Loan Policy Guidelines PDF from Google Cloud Storage.

  Returns:
    The text of the policy document (docs/loan-policy.pdf), which lists the
    debt to equity ratio and minimum customer rating for each loan type and
    amount band.
  """
  if not LOAN_DOCUMENTS_BUCKET:
    raise ValueError(
        "LOAN_DOCUMENTS_BUCKET is not set. Add the name of the GCS bucket that"
        " holds loan-policy.pdf to your .env file."
    )
  return load_pdf_text_from_gcs(LOAN_DOCUMENTS_BUCKET, LOAN_POLICY_BLOB_NAME)


def load_customer_profile() -> str:
  """Loads the customer profile PDF written by the loan officer from Google Cloud Storage.

  Returns:
    The text of the customer's profile document (docs/loan-customer-info.pdf),
    which summarizes the customer's loan history with the bank.
  """
  if not LOAN_DOCUMENTS_BUCKET:
    raise ValueError(
        "LOAN_DOCUMENTS_BUCKET is not set. Add the name of the GCS bucket that"
        " holds loan-customer-info.pdf to your .env file."
    )
  return load_pdf_text_from_gcs(LOAN_DOCUMENTS_BUCKET, LOAN_CUSTOMER_INFO_BLOB_NAME)


def extract_text_from_a2a_result(result: Any) -> str:
  """Collects every text part of an A2A JSON-RPC ``result`` into one string.

  The result of ``message/send`` is either a Message (``parts``) or a Task whose
  text lives in ``status.message.parts`` and in ``artifacts[*].parts``. All
  three shapes are handled so the tool works with any compliant agent.
  """
  if not isinstance(result, dict):
    return ""
  parts: list[Any] = []
  parts.extend(result.get("parts") or [])
  status = result.get("status") or {}
  parts.extend((status.get("message") or {}).get("parts") or [])
  for artifact in result.get("artifacts") or []:
    parts.extend((artifact or {}).get("parts") or [])

  texts = []
  for part in parts:
    if not isinstance(part, dict):
      continue
    if part.get("kind", "text") not in (None, "text"):
      continue
    if part.get("text"):
      texts.append(str(part["text"]))
  return "\n".join(texts)


def a2a_send_message(
    url: str,
    text: str,
    context_id: Optional[str] = None,
    timeout: float = A2A_REQUEST_TIMEOUT_SECONDS,
    http_post=None,
) -> str:
  """Sends one text message to an A2A agent and returns the text of its reply.

  This is a minimal A2A client (the same JSON-RPC ``message/send`` request that
  ``testing/bin/a2a.py`` sends), so the loan agent does not depend on any
  particular version of the A2A SDK to talk to the deposit agent.

  Args:
    url: The agent's A2A RPC URL, e.g. ``http://localhost:8000/a2a/deposit``.
    text: The message text to send.
    context_id: Optional A2A context (session) id to continue a conversation.
    timeout: HTTP timeout in seconds; the remote agent may take a while.
    http_post: Optional ``requests.post``-like function; tests pass a fake.
  """
  message: dict[str, Any] = {
      "role": "user",
      "messageId": str(uuid.uuid4()),
      "parts": [{"kind": "text", "text": text}],
  }
  if context_id:
    message["contextId"] = context_id
  payload = {
      "jsonrpc": "2.0",
      "id": str(uuid.uuid4()),
      "method": "message/send",
      "params": {
          "message": message,
          "configuration": {"acceptedOutputModes": ["text"]},
      },
  }
  http_post = http_post or requests.post
  response = http_post(url, json=payload, timeout=timeout)
  response.raise_for_status()
  data = response.json()
  if "error" in data:
    raise RuntimeError(f"A2A error from {url}: {data['error']}")
  return extract_text_from_a2a_result(data.get("result"))


async def ask_deposit_agent(minimum_value: float) -> str:
  """Asks the Deposit Account Agent, over the A2A protocol, whether the total balance
  across all of the customer's deposit accounts is greater than ``minimum_value``.

  The deposit agent answers with its ``check-minimum-balance`` tool and replies
  "Yes" or "No" without ever revealing the total. This is the only channel
  through which the loan agent learns anything about deposit balances.

  This function is ``async`` on purpose. All three agents run inside one
  ``adk web --a2a`` process, and ADK runs a plain (synchronous) tool function
  directly on the server's event loop. A blocking HTTP call from the loan agent
  to the deposit agent would then wait for a request that the same event loop
  can never serve, and it times out after the HTTP timeout. Running the call in
  a worker thread (``asyncio.to_thread``) keeps the loop free to serve it.

  Args:
    minimum_value: The minimum total deposit balance the loan requires.

  Returns:
    The deposit agent's reply text.
  """
  question = (
      "Is the total balance across all of my deposit accounts greater than"
      f" {minimum_value:.2f}? Please answer Yes or No."
  )
  return await asyncio.to_thread(a2a_send_message, DEPOSIT_AGENT_URL, question)


# ---------------------------------------------------------------------------
# 3. Output schemas and session state keys used by the sub-agents
# ---------------------------------------------------------------------------
# LLM sub-agents store their structured result in the session state under their
# ``output_key``. ADK saves the validated schema as a plain dict, so later
# agents read for example state["requested_loan"]["amount"].
STATE_REQUESTED_LOAN = "requested_loan"
STATE_OUTSTANDING_BALANCE = "outstanding_balance"
STATE_POLICY_CRITERIA = "policy_criteria"
STATE_CUSTOMER_PROFILE = "customer_profile"
STATE_MINIMUM_DEPOSIT_BALANCE = "minimum_deposit_balance"
STATE_EQUITY_CHECK = "equity_check"
STATE_LOAN_DECISION = "loan_decision"


class RequestedLoan(BaseModel):
  """What the customer is asking for, read from their message."""

  loan_type: str = Field(
      description=(
          "The category of loan, exactly one of: auto, recreational,"
          " home improvement, personal, mortgage, other."
      )
  )
  amount: float = Field(
      description=(
          "The dollar amount the customer wants to borrow as a number;"
          " 0 if the customer did not state an amount."
      )
  )
  summary: str = Field(description="One sentence restating the customer's request.")


class OutstandingBalance(BaseModel):
  """Total outstanding balance of all existing loans."""

  total_outstanding_balance: float = Field(
      description="Sum of the outstanding balance of all of the customer's loans."
  )


class PolicyCriteria(BaseModel):
  """The policy rules that apply to the requested loan."""

  policy_found: bool = Field(
      description=(
          "True only if the policy document has a section for the requested loan"
          " type and amount band."
      )
  )
  loan_category: str = Field(
      description="The policy section that applies (empty if none)."
  )
  debt_to_equity_ratio: float = Field(
      description="The debt to equity ratio from that section (0 if none)."
  )
  minimum_rating: str = Field(
      description=(
          "The lowest customer rating accepted by that section, one of Poor,"
          " Fair, Good, Great, Excellent (empty string if none)."
      )
  )


class CustomerProfile(BaseModel):
  """The customer's rating, judged from the profile written by the loan officer."""

  customer_name: str = Field(description="The customer's name as written in the document.")
  rating: str = Field(
      description="Exactly one of: Excellent, Great, Good, Fair, Poor."
  )
  summary: str = Field(description="One sentence summarizing the customer's loan history.")


class EquityCheck(BaseModel):
  """Result of asking the Deposit Account Agent whether deposits clear the minimum."""

  is_above_minimum: bool = Field(
      description="True if the deposit agent answered Yes, false if it answered No."
  )
  deposit_agent_reply: str = Field(description="The deposit agent's reply text.")


class LoanDecision(BaseModel):
  """Final decision of the loan approval workflow and the message for the customer."""

  approved: bool = Field(description="True if the loan application is approved.")
  outcome: str = Field(
      description="Exactly one of: approved, rejected, needs_info."
  )
  message: str = Field(
      description=(
          "The friendly message for the customer. Approvals say that a loan"
          " officer will contact them. Rejections give no policy details,"
          " thresholds or ratings."
      )
  )


# ---------------------------------------------------------------------------
# 4. TotalValueAgent: a custom, non-LLM agent that does the math in code
# ---------------------------------------------------------------------------
def compute_minimum_deposit_balance(
    total_outstanding_balance: float,
    requested_amount: float,
    debt_to_equity_ratio: float,
) -> float:
  """Computes the minimum deposit balance required for a new loan.

  The bank's policy memo defines the "Debt to Equity Ratio" as the most debt a
  customer may have with the bank (existing plus new loans) for each dollar on
  deposit: ``minimum equity = total debt / ratio``.

  Args:
    total_outstanding_balance: Sum of the outstanding balances of all existing loans.
    requested_amount: The amount the customer wants to borrow.
    debt_to_equity_ratio: The ratio from the policy for this loan type and amount.

  Returns:
    The minimum total deposit balance, rounded to cents.

  Raises:
    ValueError: If any amount is negative or the ratio is not a positive number.
  """
  if total_outstanding_balance < 0 or requested_amount < 0:
    raise ValueError("Balances and amounts must not be negative.")
  if debt_to_equity_ratio <= 0:
    raise ValueError("debt_to_equity_ratio must be a positive number.")
  total_debt = float(total_outstanding_balance) + float(requested_amount)
  return round(total_debt / float(debt_to_equity_ratio), 2)


def _text_event(
    agent: BaseAgent, ctx: InvocationContext, text: str, state_delta: dict
) -> Event:
  """Builds an event that shows ``text`` and writes ``state_delta`` to the session."""
  return Event(
      author=agent.name,
      invocation_id=ctx.invocation_id,
      branch=ctx.branch,
      content=Content(parts=[Part(text=text)]),
      actions=EventActions(state_delta=state_delta),
  )


class TotalValueAgent(BaseAgent):
  """Custom agent (no LLM) that computes the minimum deposit balance for the request.

  It reads the requested loan, the total outstanding loan balance and the
  debt to equity ratio that earlier sub-agents stored in the session state,
  applies ``compute_minimum_deposit_balance`` in plain Python, and stores the
  result in the state under ``minimum_deposit_balance`` for the next step.
  Keeping the arithmetic out of the model makes the number deterministic and
  auditable.
  """

  def __init__(
      self,
      name: str,
  ):
    super().__init__(
        name=name,
        description=(
            "Computes the minimum deposit balance required for the requested"
            " loan from the total outstanding balance and the policy's debt to"
            " equity ratio."
        ),
    )

  async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
    state = ctx.session.state
    requested = state.get(STATE_REQUESTED_LOAN) or {}
    balance = state.get(STATE_OUTSTANDING_BALANCE) or {}
    policy = state.get(STATE_POLICY_CRITERIA) or {}

    total_outstanding = float(balance.get("total_outstanding_balance") or 0.0)
    requested_amount = float(requested.get("amount") or 0.0)
    ratio = float(policy.get("debt_to_equity_ratio") or 0.0)

    if ratio > 0:
      minimum = compute_minimum_deposit_balance(
          total_outstanding, requested_amount, ratio
      )
      logger.info(
          "%s: minimum deposit balance %.2f (debt %.2f / ratio %.2f)",
          self.name,
          minimum,
          total_outstanding + requested_amount,
          ratio,
      )
    else:
      # No policy ratio applies to this loan type. The decision step rejects
      # the application because no policy covers it; record 0 so the equity
      # check still has a well-defined number to ask about.
      minimum = 0.0
      logger.warning(
          "%s: no debt to equity ratio found for %s; recording 0",
          self.name,
          requested.get("loan_type"),
      )

    yield _text_event(
        self,
        ctx,
        "Computed the minimum deposit balance required for this application.",
        {STATE_MINIMUM_DEPOSIT_BALANCE: minimum},
    )


# ---------------------------------------------------------------------------
# 5. The LLM sub-agents and the orchestration of the approval workflow
# ---------------------------------------------------------------------------
get_requested_value_agent = LlmAgent(
    name="get_requested_value_agent",
    model=model,
    description=(
        "Determines the type of loan the customer wants and the amount they are"
        " asking for."
    ),
    instruction=load_instructions("loan-request-prompt.txt"),
    output_schema=RequestedLoan,
    output_key=STATE_REQUESTED_LOAN,
)

outstanding_balance_agent = LlmAgent(
    name="outstanding_balance_agent",
    model=model,
    description="Gets the total outstanding balance of all of the customer's loans.",
    instruction=load_instructions("outstanding-balance-prompt.txt"),
    tools=[get_total_outstanding_balance_tool],
    output_schema=OutstandingBalance,
    output_key=STATE_OUTSTANDING_BALANCE,
)

policy_agent = LlmAgent(
    name="policy_agent",
    model=model,
    description=(
        "Loads the loan policy guidelines PDF from cloud storage and extracts the"
        " debt to equity ratio and minimum customer rating for the requested loan"
        " type and amount."
    ),
    instruction=load_instructions("policy-prompt.txt"),
    tools=[load_loan_policy],
    output_schema=PolicyCriteria,
    output_key=STATE_POLICY_CRITERIA,
)

user_profile_agent = LlmAgent(
    name="user_profile_agent",
    model=model,
    description=(
        "Loads the customer profile PDF from cloud storage and determines the"
        " customer's rating."
    ),
    instruction=load_instructions("user-profile-base-prompt.txt"),
    tools=[load_customer_profile],
    output_schema=CustomerProfile,
    output_key=STATE_CUSTOMER_PROFILE,
)

check_equity_agent = LlmAgent(
    name="check_equity_agent",
    model=model,
    description=(
        "Asks the Deposit Account Agent, over A2A, whether the total deposit"
        " balance is above the minimum required value."
    ),
    instruction=load_instructions("check-equity-prompt.txt"),
    tools=[ask_deposit_agent],
    output_schema=EquityCheck,
    output_key=STATE_EQUITY_CHECK,
)

# Instantiate the TotalValueAgent to use.
total_value_agent = TotalValueAgent(name="total_value_agent")


# ---------------------------------------------------------------------------
# 6. Deterministic decision logic and the final decision guardrail
# ---------------------------------------------------------------------------
# Customer ratings from the policy memo, ordered from worst to best.
RATING_SCALE = {"Poor": 1, "Fair": 2, "Good": 3, "Great": 4, "Excellent": 5}

OUTCOME_APPROVED = "approved"
OUTCOME_REJECTED = "rejected"
OUTCOME_NEEDS_INFO = "needs_info"


def _rating_value(rating: Any) -> int:
  """Maps a rating word to its position on the scale (0 when unrecognized)."""
  return RATING_SCALE.get(str(rating or "").strip().capitalize(), 0)


def evaluate_loan(
    requested_loan: dict,
    policy_criteria: dict,
    customer_profile: dict,
    equity_check: dict,
) -> dict:
  """Applies the bank's policy rules in code and returns the decision facts.

  This is the authoritative decision logic. The final decision agent produces a
  friendly message, and ``enforce_decision_guardrail`` makes sure its verdict
  matches what this function returns.

  Args:
    requested_loan: ``requested_loan`` state value (loan_type, amount).
    policy_criteria: ``policy_criteria`` state value.
    customer_profile: ``customer_profile`` state value (rating).
    equity_check: ``equity_check`` state value (is_above_minimum).

  Returns:
    A dict with ``approved``, ``outcome`` and internal ``reasons`` (never shown
    to the customer).
  """
  requested_loan = requested_loan or {}
  policy_criteria = policy_criteria or {}
  customer_profile = customer_profile or {}
  equity_check = equity_check or {}

  loan_type = str(requested_loan.get("loan_type") or "").strip().lower()
  amount = float(requested_loan.get("amount") or 0.0)
  if amount <= 0 or not loan_type or loan_type == "other":
    return {
        "approved": False,
        "outcome": OUTCOME_NEEDS_INFO,
        "reasons": ["missing_loan_type_or_amount"],
    }

  reasons = []
  if not policy_criteria.get("policy_found"):
    reasons.append("no_policy_for_loan_type")
  rating = _rating_value(customer_profile.get("rating"))
  minimum_rating = _rating_value(policy_criteria.get("minimum_rating"))
  rating_ok = rating > 0 and minimum_rating > 0 and rating >= minimum_rating
  reasons.append("rating_ok" if rating_ok else "rating_below_minimum")
  equity_ok = bool(equity_check.get("is_above_minimum"))
  reasons.append("equity_ok" if equity_ok else "equity_below_minimum")

  approved = rating_ok and equity_ok and "no_policy_for_loan_type" not in reasons
  return {
      "approved": approved,
      "outcome": OUTCOME_APPROVED if approved else OUTCOME_REJECTED,
      "reasons": reasons,
  }


def _format_amount(amount: float) -> str:
  return f"${amount:,.2f}"


def _loan_phrase(requested_loan: dict) -> str:
  loan_type = str((requested_loan or {}).get("loan_type") or "").strip().lower() or "loan"
  article = "an" if loan_type[0] in "aeiou" else "a"
  return f"{article} {loan_type} loan"


def build_approval_message(requested_loan: dict) -> str:
  """The safe approval message: names the request and promises a loan officer call."""
  requested_loan = requested_loan or {}
  amount = float(requested_loan.get("amount") or 0.0)
  return (
      f"Great news! Your {_loan_phrase(requested_loan)} application for"
      f" {_format_amount(amount)} has been approved."
      " A loan officer will be contacting you shortly to finalize the details."
  )


def build_rejection_message(requested_loan: dict) -> str:
  """The safe rejection message: polite, thankful, and with no reasons at all."""
  requested_loan = requested_loan or {}
  amount = float(requested_loan.get("amount") or 0.0)
  return (
      f"Thank you for applying for {_loan_phrase(requested_loan)} of"
      f" {_format_amount(amount)}. After reviewing your application, we are"
      " unable to approve it at this time. We appreciate you banking with"
      " Example National Bank and hope we can help you with other needs in the"
      " future."
  )


def build_needs_info_message(requested_loan: dict) -> str:
  """The message used when the request has no usable loan type or amount."""
  return (
      "I'd be happy to start a loan application for you. Could you tell me the"
      " type of loan you are interested in and the amount you would like to"
      " borrow?"
  )


def contains_policy_details(
    message: str,
    policy_criteria: dict,
    customer_profile: dict,
    minimum_deposit_balance: Any,
) -> bool:
  """Returns True if ``message`` leaks information from or derived from the policy.

  Checks for the policy's numbers (ratio, minimum deposit balance), rating
  words, and the vocabulary of the policy document. Used on rejection messages,
  which must not contain any of it.
  """
  text = str(message or "").lower()
  # Normalize "4,597.61" to "4597.61" so comma-formatted amounts are caught too.
  text = re.sub(r"(?<=\d),(?=\d)", "", text)
  if not text.strip():
    return False

  numbers = []
  if policy_criteria:
    ratio = policy_criteria.get("debt_to_equity_ratio")
    if ratio not in (None, 0, 0.0):
      numbers.append(str(ratio))
  if minimum_deposit_balance not in (None, "", 0, 0.0):
    numbers.append(f"{float(minimum_deposit_balance):.2f}")
  for number in numbers:
    # Whole-token match so that "7" does not match inside "10,000.70".
    if re.search(rf"(?<![\d.]){re.escape(number)}(?![\d.])", text):
      return True

  forbidden_words = (
      "ratio",
      "rating",
      "policy",
      "criteria",
      "threshold",
      "minimum",
      "equity",
      "excellent",
      "great",
      "good",
      "fair",
      "poor",
      "credit",
      "deposit balance",
      "outstanding",
  )
  # Whole words only: "ratio" must not match inside "consideration".
  return any(re.search(rf"\b{re.escape(word)}\b", text) for word in forbidden_words)


def sanitize_decision_message(
    message: str,
    decision: dict,
    requested_loan: dict,
    policy_criteria: dict,
    customer_profile: dict,
    minimum_deposit_balance: Any,
) -> str:
  """Keeps a model-written decision message only when it is safe; else uses a template.

  Args:
    message: The message written by the final decision agent.
    decision: The authoritative decision from ``evaluate_loan``.
    requested_loan, policy_criteria, customer_profile, minimum_deposit_balance:
      State values used to check for leaked details.

  Returns:
    A message that is safe to show the customer: approvals mention a loan
    officer, rejections and clarification requests contain no policy details.
  """
  decision = decision or {}
  message = str(message or "").strip()
  outcome = decision.get("outcome")

  if outcome == OUTCOME_APPROVED:
    if "loan officer" in message.lower():
      return message
    return build_approval_message(requested_loan)

  if outcome == OUTCOME_NEEDS_INFO:
    return build_needs_info_message(requested_loan)

  if message and not contains_policy_details(
      message, policy_criteria, customer_profile, minimum_deposit_balance
  ):
    return message
  return build_rejection_message(requested_loan)


def _parse_json_lenient(text: str) -> Any:
  """Parses the JSON object inside a model response, tolerating code fences."""
  cleaned = str(text or "").strip()
  if cleaned.startswith("```"):
    cleaned = cleaned.strip("`")
    if cleaned.lower().startswith("json"):
      cleaned = cleaned[4:]
  start = cleaned.find("{")
  end = cleaned.rfind("}")
  if start == -1 or end == -1 or end < start:
    return None
  try:
    return json.loads(cleaned[start : end + 1])
  except json.JSONDecodeError:
    return None


def enforce_decision_guardrail(
    callback_context: CallbackContext, llm_response: LlmResponse
) -> Optional[LlmResponse]:
  """``after_model_callback`` of the final decision agent.

  Defense in depth for the customer-facing decision:

  1. The verdict is recomputed in code with ``evaluate_loan`` from the session
     state. If the model approved an application the rules reject (or the
     other way round), the code wins.
  2. The message is passed through ``sanitize_decision_message``: approvals
     must mention a loan officer, rejections must not contain policy numbers,
     thresholds or ratings.

  Returns the corrected response, or None to leave the model's response as is
  (for example when it is not a JSON object, which ADK's schema validation will
  then report).
  """
  if not llm_response.content or not llm_response.content.parts:
    return None
  text = "".join(
      part.text for part in llm_response.content.parts if part.text and not part.thought
  )
  parsed = _parse_json_lenient(text)
  if not isinstance(parsed, dict):
    return None

  state = callback_context.state
  requested_loan = state.get(STATE_REQUESTED_LOAN)
  policy_criteria = state.get(STATE_POLICY_CRITERIA)
  customer_profile = state.get(STATE_CUSTOMER_PROFILE)
  equity_check = state.get(STATE_EQUITY_CHECK)
  minimum_deposit_balance = state.get(STATE_MINIMUM_DEPOSIT_BALANCE)
  if not all(
      isinstance(value, dict)
      for value in (requested_loan, policy_criteria, customer_profile, equity_check)
  ):
    return None

  decision = evaluate_loan(
      requested_loan, policy_criteria, customer_profile, equity_check
  )
  if bool(parsed.get("approved")) != decision["approved"]:
    logger.warning(
        "Decision guardrail: model said approved=%s, policy rules say approved=%s"
        " (%s); using the policy rules.",
        parsed.get("approved"),
        decision["approved"],
        decision.get("reasons"),
    )

  message = sanitize_decision_message(
      str(parsed.get("message") or ""),
      decision,
      requested_loan,
      policy_criteria,
      customer_profile,
      minimum_deposit_balance,
  )
  corrected = LoanDecision(
      approved=decision["approved"],
      outcome=decision["outcome"],
      message=message,
  )

  altered = llm_response.model_copy(deep=True)
  altered.content = Content(role="model", parts=[Part(text=corrected.model_dump_json())])
  return altered


final_decision_agent = LlmAgent(
    name="final_decision_agent",
    model=model,
    description=(
        "Decides whether the customer receives the loan based on the equity"
        " check and customer rating, and writes the friendly answer."
    ),
    instruction=load_instructions("approval-report-prompt.txt"),
    output_schema=LoanDecision,
    output_key=STATE_LOAN_DECISION,
    after_model_callback=enforce_decision_guardrail,
)


# The three fact-finding steps do not depend on each other, so they run in
# parallel once the request is understood. The policy step needs the requested
# loan, which is why it sits after get_requested_value_agent.
gather_information_agent = ParallelAgent(
    name="gather_information_agent",
    description=(
        "Collects the outstanding loan balance, the policy criteria and the"
        " customer profile in parallel."
    ),
    sub_agents=[outstanding_balance_agent, policy_agent, user_profile_agent],
)

class PauseAgent(BaseAgent):
  """Waits a fixed time between workflow stages.

  The VM Lab project has a Gemini quota of 10,000 input tokens per minute per
  model. Run back to back, the approval workflow spends more than that inside
  one request and the model answers 429 RESOURCE_EXHAUSTED. A pause between
  stages lets each stage start in a new one-minute window. The pause length
  comes from LOAN_STAGE_PAUSE_SECONDS (default 0, which adds no waiting).
  """

  seconds: float = 0.0  # pydantic field: BaseAgent only keeps declared fields

  def __init__(self, name: str, seconds: float):
    super().__init__(name=name, seconds=seconds)
    if seconds > 0:
      self.description = (
          f"Waits {seconds:.0f} seconds so the next stage starts in a new"
          " one-minute model quota window."
      )

  async def _run_async_impl(self, ctx: InvocationContext) -> AsyncGenerator[Event, None]:
    if self.seconds > 0:
      logger.info("%s: waiting %.0f seconds", self.name, self.seconds)
      await asyncio.sleep(self.seconds)
    yield Event(author=self.name, invocation_id=ctx.invocation_id)


# The loan approval sub-agent of the root loan agent. Each step stores its
# result in the session state for the next one:
#   requested_loan -> (outstanding_balance, policy_criteria, customer_profile)
#   -> minimum_deposit_balance -> equity_check -> loan_decision
# The two PauseAgents separate the stages that spend the most input tokens.
LOAN_STAGE_PAUSE_SECONDS = float(os.environ.get("LOAN_STAGE_PAUSE_SECONDS", "0"))
loan_approval_agent = SequentialAgent(
    name="loan_approval_agent",
    description=(
        "Runs the bank's loan approval workflow for a new loan request:"
        " understands the request, gathers the facts, computes the minimum"
        " deposit balance, checks deposits with the Deposit Account Agent over"
        " A2A, and gives the customer the decision."
    ),
    sub_agents=[
        get_requested_value_agent,
        PauseAgent("quota_pause_after_request", LOAN_STAGE_PAUSE_SECONDS),
        gather_information_agent,
        PauseAgent("quota_pause_after_gathering", LOAN_STAGE_PAUSE_SECONDS),
        total_value_agent,
        check_equity_agent,
        final_decision_agent,
    ],
)
