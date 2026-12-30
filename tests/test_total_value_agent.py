"""(e) TotalValueAgent: the custom, non-LLM agent that does the policy math."""

from __future__ import annotations

import asyncio

import pytest
from conftest import make_invocation_context
from google.adk.agents import BaseAgent, LlmAgent
from loan import loan

# Numbers from the official sample data (docs/loan.sql, docs/deposit.sql).
TOTAL_OUTSTANDING = 12024.04 + 10159.25  # 22183.29
POLICY_AUTO_10K_AND_UP = {
    "policy_found": True,
    "loan_category": "Auto Loans $10,000 and up",
    "debt_to_equity_ratio": 7,
    "minimum_rating": "Good",
}


def collect(agen):
  return asyncio.run(_gather(agen))


async def _gather(agen):
  return [event async for event in agen]


def test_minimum_deposit_balance_is_total_debt_divided_by_the_ratio():
  # Policy memo: minimum equity = total debt (existing + new loan) / ratio.
  assert loan.compute_minimum_deposit_balance(50000, 20000, 0.5) == 140000.0
  assert loan.compute_minimum_deposit_balance(1000, 0, 4) == 250.0
  assert loan.compute_minimum_deposit_balance(22183.29, 10000, 7) == 4597.61
  assert loan.compute_minimum_deposit_balance(22183.29, 700, 200) == 114.42


def test_minimum_deposit_balance_is_deterministic_and_rounded_to_cents():
  results = {
      loan.compute_minimum_deposit_balance(22183.29, 10000, 7) for _ in range(20)
  }
  assert results == {4597.61}


@pytest.mark.parametrize(
    "balance, amount, ratio",
    [(100, 0, 0), (100, 0, -1), (-1, 0, 2), (0, -5, 2)],
)
def test_minimum_deposit_balance_rejects_invalid_inputs(balance, amount, ratio):
  with pytest.raises(ValueError):
    loan.compute_minimum_deposit_balance(balance, amount, ratio)


def test_total_value_agent_is_a_custom_agent_without_an_llm():
  assert isinstance(loan.total_value_agent, loan.TotalValueAgent)
  assert isinstance(loan.total_value_agent, BaseAgent)
  assert not isinstance(loan.total_value_agent, LlmAgent)
  assert loan.total_value_agent.name == "total_value_agent"


def test_total_value_agent_writes_the_minimum_to_the_session_state():
  state = {
      loan.STATE_REQUESTED_LOAN: {"loan_type": "auto", "amount": 10000.0},
      loan.STATE_OUTSTANDING_BALANCE: {"total_outstanding_balance": TOTAL_OUTSTANDING},
      loan.STATE_POLICY_CRITERIA: POLICY_AUTO_10K_AND_UP,
  }
  events = collect(loan.total_value_agent._run_async_impl(make_invocation_context(state)))

  assert len(events) == 1
  event = events[0]
  assert event.author == "total_value_agent"
  assert event.actions.state_delta == {
      loan.STATE_MINIMUM_DEPOSIT_BALANCE: 4597.61
  }
  # The visible step text must not leak the policy-derived number.
  assert "4597.61" not in event.content.parts[0].text


def test_total_value_agent_uses_the_requested_amount_in_the_total_debt():
  state = {
      loan.STATE_REQUESTED_LOAN: {"loan_type": "personal", "amount": 700.0},
      loan.STATE_OUTSTANDING_BALANCE: {"total_outstanding_balance": TOTAL_OUTSTANDING},
      loan.STATE_POLICY_CRITERIA: {
          "policy_found": True,
          "loan_category": "Personal Loans $500 up to $5000",
          "debt_to_equity_ratio": 200,
          "minimum_rating": "Good",
      },
  }
  events = collect(loan.total_value_agent._run_async_impl(make_invocation_context(state)))
  assert events[0].actions.state_delta[loan.STATE_MINIMUM_DEPOSIT_BALANCE] == 114.42


def test_total_value_agent_records_zero_when_no_policy_ratio_applies():
  """A loan type the policy does not cover has ratio 0; the decision step rejects it."""
  state = {
      loan.STATE_REQUESTED_LOAN: {"loan_type": "mortgage", "amount": 500000.0},
      loan.STATE_OUTSTANDING_BALANCE: {"total_outstanding_balance": TOTAL_OUTSTANDING},
      loan.STATE_POLICY_CRITERIA: {
          "policy_found": False,
          "loan_category": "",
          "debt_to_equity_ratio": 0,
          "minimum_rating": "",
      },
  }
  events = collect(loan.total_value_agent._run_async_impl(make_invocation_context(state)))
  assert events[0].actions.state_delta[loan.STATE_MINIMUM_DEPOSIT_BALANCE] == 0.0


def test_total_value_agent_tolerates_missing_state_values():
  events = collect(loan.total_value_agent._run_async_impl(make_invocation_context({})))
  assert events[0].actions.state_delta[loan.STATE_MINIMUM_DEPOSIT_BALANCE] == 0.0
