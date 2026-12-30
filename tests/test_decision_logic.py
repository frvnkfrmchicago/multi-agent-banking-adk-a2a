"""(g) Final decision logic: correct verdicts and safe customer messages."""

from __future__ import annotations

import json

import pytest
from conftest import make_callback_context
from google.adk.models import LlmResponse
from google.genai.types import Content, Part

from loan import loan

# Facts taken from the official sample data and policy PDF.
# Chris Scott: total outstanding loans 22183.29, deposits 6730.50, rating Good.
PROFILE_GOOD = {"customer_name": "Chris Scott", "rating": "Good", "summary": "eight loans"}
EQUITY_OK = {"is_above_minimum": True, "deposit_agent_reply": "Yes, ..."}
EQUITY_NOT_OK = {"is_above_minimum": False, "deposit_agent_reply": "No, ..."}
REQUEST_AUTO_10K = {"loan_type": "auto", "amount": 10000.0, "summary": "car"}
POLICY_AUTO_10K = {
    "policy_found": True,
    "loan_category": "Auto Loans $10,000 and up",
    "debt_to_equity_ratio": 7,
    "minimum_rating": "Good",
}
REQUEST_PERSONAL_10K = {"loan_type": "personal", "amount": 10000.0}
POLICY_PERSONAL_10K = {
    "policy_found": True,
    "loan_category": "Personal Loans $5000 and up",
    "debt_to_equity_ratio": 100,
    "minimum_rating": "Great",
}
POLICY_MORTGAGE = {
    "policy_found": False,
    "loan_category": "",
    "debt_to_equity_ratio": 0,
    "minimum_rating": "",
}
POLICY_NUMBERS_AND_WORDS = (
    "7",
    "4597.61",
    "22183",
    "ratio",
    "policy",
    "rating",
    "good",
    "great",
    "excellent",
    "fair",
    "poor",
    "minimum",
    "equity",
    "threshold",
    "deposit",
)


# --- evaluate_loan ---------------------------------------------------------
def test_approves_when_rating_and_equity_pass():
  decision = loan.evaluate_loan(
      REQUEST_AUTO_10K, POLICY_AUTO_10K, PROFILE_GOOD, EQUITY_OK
  )
  assert decision["approved"] is True
  assert decision["outcome"] == loan.OUTCOME_APPROVED


def test_rejects_when_deposits_are_below_the_minimum():
  decision = loan.evaluate_loan(
      REQUEST_AUTO_10K, POLICY_AUTO_10K, PROFILE_GOOD, EQUITY_NOT_OK
  )
  assert decision["approved"] is False
  assert decision["outcome"] == loan.OUTCOME_REJECTED
  assert "equity_below_minimum" in decision["reasons"]


def test_rejects_when_rating_is_below_the_policy_minimum():
  # Personal loans of $5000 and up require Great; Chris is Good.
  decision = loan.evaluate_loan(
      REQUEST_PERSONAL_10K, POLICY_PERSONAL_10K, PROFILE_GOOD, EQUITY_OK
  )
  assert decision["approved"] is False
  assert "rating_below_minimum" in decision["reasons"]


def test_rejects_when_the_policy_has_no_criteria_for_the_loan_type():
  decision = loan.evaluate_loan(
      {"loan_type": "mortgage", "amount": 500000.0}, POLICY_MORTGAGE, PROFILE_GOOD, EQUITY_OK
  )
  assert decision["approved"] is False
  assert decision["outcome"] == loan.OUTCOME_REJECTED
  assert "no_policy_for_loan_type" in decision["reasons"]


@pytest.mark.parametrize(
    "loan_request",
    [
        {"loan_type": "recreational", "amount": 0.0},
        {"loan_type": "", "amount": 500.0},
        {"loan_type": "other", "amount": 500.0},
        {},
        None,
    ],
)
def test_asks_for_more_info_when_type_or_amount_is_missing(loan_request):
  decision = loan.evaluate_loan(loan_request, POLICY_AUTO_10K, PROFILE_GOOD, EQUITY_OK)
  assert decision["approved"] is False
  assert decision["outcome"] == loan.OUTCOME_NEEDS_INFO


@pytest.mark.parametrize(
    "loan_type, amount, rating, equity_ok, expected",
    [
        ("auto", 10000, "Good", True, True),  # ratio 7 -> needs 4597.61, deposits 6730.50
        ("auto", 9999, "Fair", True, True),  # ratio 5 -> needs 6436.46
        ("auto", 25000, "Good", False, False),  # ratio 7 -> needs 6740.47 > 6730.50
        ("personal", 100, "Poor", True, True),  # ratio 1000, Poor or better
        ("personal", 700, "Good", True, True),  # ratio 200, Good or better
        ("personal", 10000, "Good", True, False),  # needs Great
        ("personal", 10000, "Great", True, True),
        ("recreational", 5000, "Fair", True, False),  # needs Good
        ("home improvement", 15000, "Fair", True, True),  # under $20,000 -> Fair or better
        ("home improvement", 25000, "Poor", True, False),  # $20,000 and up -> Fair or better
        ("mortgage", 500000, "Excellent", True, False),  # not covered by the policy
    ],
)
def test_decisions_for_the_policy_table(loan_type, amount, rating, equity_ok, expected):
  ratios = {
      ("auto", 10000): (7, "Good"),
      ("auto", 9999): (5, "Fair"),
      ("auto", 25000): (7, "Good"),
      ("personal", 100): (1000, "Poor"),
      ("personal", 700): (200, "Good"),
      ("personal", 10000): (100, "Great"),
      ("recreational", 5000): (6, "Good"),
      ("home improvement", 15000): (4, "Fair"),
      ("home improvement", 25000): (6, "Fair"),
  }
  ratio, minimum = ratios.get((loan_type, amount), (0, ""))
  policy = {
      "policy_found": bool(ratio),
      "loan_category": "",
      "debt_to_equity_ratio": ratio,
      "minimum_rating": minimum,
  }
  profile = {"customer_name": "Chris Scott", "rating": rating, "summary": ""}
  equity = {"is_above_minimum": equity_ok, "deposit_agent_reply": ""}
  decision = loan.evaluate_loan({"loan_type": loan_type, "amount": float(amount)}, policy, profile, equity)
  assert decision["approved"] is expected


def test_unrecognized_rating_words_never_approve():
  decision = loan.evaluate_loan(
      REQUEST_AUTO_10K, POLICY_AUTO_10K, {"rating": "Superb"}, EQUITY_OK
  )
  assert decision["approved"] is False


# --- messages --------------------------------------------------------------
def test_approval_message_mentions_a_loan_officer_and_the_request():
  message = loan.build_approval_message(REQUEST_AUTO_10K)
  assert "loan officer" in message.lower()
  assert "contacting you shortly" in message.lower()
  assert "$10,000.00" in message
  assert "auto loan" in message


def test_rejection_message_is_polite_and_reveals_no_policy_details():
  message = loan.build_rejection_message(REQUEST_AUTO_10K).lower()
  assert "thank you" in message
  for forbidden in POLICY_NUMBERS_AND_WORDS:
    assert forbidden not in message, f"rejection leaks '{forbidden}'"
  # Only the customer's own amount may appear.
  assert "$10,000.00" in message
  assert "loan officer" not in message


def test_needs_info_message_asks_for_type_and_amount_and_nothing_else():
  message = loan.build_needs_info_message({}).lower()
  assert "type of loan" in message and "amount" in message
  for forbidden in POLICY_NUMBERS_AND_WORDS:
    assert forbidden not in message


def test_contains_policy_details_detects_numbers_and_rating_words():
  assert loan.contains_policy_details(
      "Your rating of Good is below the required ratio of 7.",
      POLICY_AUTO_10K,
      PROFILE_GOOD,
      4597.61,
  )
  assert loan.contains_policy_details("Deposit balance is below 4597.61.", {}, {}, 4597.61)
  assert loan.contains_policy_details("You would need $4,597.61 on deposit.", POLICY_AUTO_10K, PROFILE_GOOD, 4597.61)
  assert not loan.contains_policy_details(
      "Thank you for applying. We are unable to approve it at this time.",
      POLICY_AUTO_10K,
      PROFILE_GOOD,
      4597.61,
  )


def test_contains_policy_details_matches_whole_words_only():
  """Words like "consideration" or "goodwill" must not trip the filter."""
  assert not loan.contains_policy_details(
      "After careful consideration we cannot offer this loan; we wish you goodwill.",
      POLICY_AUTO_10K,
      PROFILE_GOOD,
      4597.61,
  )
  # The ratio 7 must not match inside another number such as 10,000.70 or 17.
  assert not loan.contains_policy_details(
      "Your auto loan of $17.00 or $10,000.70 cannot be approved.",
      POLICY_AUTO_10K,
      PROFILE_GOOD,
      4597.61,
  )
  assert loan.contains_policy_details("The ratio is 7.", POLICY_AUTO_10K, PROFILE_GOOD, 4597.61)


# --- the after_model_callback guardrail --------------------------------------
def state_for(request, policy, equity, minimum):
  return {
      loan.STATE_REQUESTED_LOAN: request,
      loan.STATE_POLICY_CRITERIA: policy,
      loan.STATE_CUSTOMER_PROFILE: PROFILE_GOOD,
      loan.STATE_EQUITY_CHECK: equity,
      loan.STATE_MINIMUM_DEPOSIT_BALANCE: minimum,
  }


def response_with(text: str) -> LlmResponse:
  return LlmResponse(content=Content(role="model", parts=[Part(text=text)]))


def run_guardrail(state, text):
  return loan.enforce_decision_guardrail(make_callback_context(state), response_with(text))


def parsed(response: LlmResponse) -> dict:
  return json.loads(response.content.parts[0].text)


def test_guardrail_keeps_a_safe_model_written_approval():
  state = state_for(REQUEST_AUTO_10K, POLICY_AUTO_10K, EQUITY_OK, 4597.61)
  text = json.dumps(
      {
          "approved": True,
          "outcome": "approved",
          "message": "Great news about your auto loan for $10,000.00! A loan officer will contact you shortly.",
      }
  )
  result = parsed(run_guardrail(state, text))
  assert result["approved"] is True
  assert result["outcome"] == "approved"
  assert "loan officer" in result["message"]


def test_guardrail_adds_the_loan_officer_to_an_approval_that_lacks_it():
  state = state_for(REQUEST_AUTO_10K, POLICY_AUTO_10K, EQUITY_OK, 4597.61)
  result = parsed(run_guardrail(state, json.dumps({"approved": True, "message": "You are approved!"})))
  assert result["approved"] is True
  assert "loan officer" in result["message"].lower()


def test_guardrail_overrides_a_wrong_approval_and_strips_policy_details():
  # The model approves a $10,000 personal loan although the policy needs Great.
  state = state_for(REQUEST_PERSONAL_10K, POLICY_PERSONAL_10K, EQUITY_OK, 321.83)
  text = json.dumps(
      {
          "approved": True,
          "outcome": "approved",
          "message": "Approved! Your Good rating beats the ratio of 100 (minimum 321.83).",
      }
  )
  result = parsed(run_guardrail(state, text))
  assert result["approved"] is False
  assert result["outcome"] == "rejected"
  assert result["message"] == loan.build_rejection_message(REQUEST_PERSONAL_10K)
  for forbidden in POLICY_NUMBERS_AND_WORDS:
    assert forbidden not in result["message"].lower()


def test_guardrail_replaces_a_leaky_rejection_with_the_safe_template():
  state = state_for(REQUEST_AUTO_10K, POLICY_AUTO_10K, EQUITY_NOT_OK, 4597.61)
  text = json.dumps(
      {
          "approved": False,
          "outcome": "rejected",
          "message": "Sorry, your deposit balance of 6730.50 is below the minimum 4597.61 required by the policy (ratio 7).",
      }
  )
  result = parsed(run_guardrail(state, text))
  assert result["approved"] is False
  assert result["message"] == loan.build_rejection_message(REQUEST_AUTO_10K)
  assert "6730" not in result["message"] and "ratio" not in result["message"].lower()


def test_guardrail_keeps_a_polite_rejection_without_details():
  state = state_for(REQUEST_AUTO_10K, POLICY_AUTO_10K, EQUITY_NOT_OK, 4597.61)
  original = (
      "Thank you for applying for an auto loan of $10,000.00. After careful"
      " consideration we are unable to offer you this loan at this time."
  )
  result = parsed(run_guardrail(state, json.dumps({"approved": False, "message": original})))
  assert result["approved"] is False
  assert result["outcome"] == "rejected"
  assert result["message"] == original


def test_guardrail_forces_a_clarification_request_when_information_is_missing():
  state = state_for(
      {"loan_type": "recreational", "amount": 0.0}, POLICY_AUTO_10K, EQUITY_OK, 0.0
  )
  text = json.dumps({"approved": True, "outcome": "approved", "message": "Approved!"})
  result = parsed(run_guardrail(state, text))
  assert result["approved"] is False
  assert result["outcome"] == "needs_info"
  assert result["message"] == loan.build_needs_info_message({"loan_type": "recreational", "amount": 0.0})


def test_guardrail_tolerates_markdown_fences_around_the_json():
  state = state_for(REQUEST_AUTO_10K, POLICY_AUTO_10K, EQUITY_OK, 4597.61)
  text = "```json\n" + json.dumps({"approved": True, "message": "Approved, a loan officer will call."}) + "\n```"
  assert parsed(run_guardrail(state, text))["approved"] is True


def test_guardrail_leaves_non_json_and_incomplete_state_alone():
  state = state_for(REQUEST_AUTO_10K, POLICY_AUTO_10K, EQUITY_OK, 4597.61)
  assert run_guardrail(state, "not json at all") is None
  incomplete = {loan.STATE_REQUESTED_LOAN: REQUEST_AUTO_10K}
  assert run_guardrail(incomplete, json.dumps({"approved": True, "message": "x"})) is None
  assert loan.enforce_decision_guardrail(make_callback_context(state), LlmResponse(content=None)) is None
