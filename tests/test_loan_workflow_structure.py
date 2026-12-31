"""(f) The loan approval workflow: orchestration, sub-agents, state and independence."""

from __future__ import annotations

import re

import pytest
from conftest import PROJECT_ROOT
from google.adk.agents import LlmAgent, ParallelAgent, SequentialAgent
from pydantic import BaseModel

import loan.agent as loan_agent
from loan import loan

LLM_SUB_AGENTS = [
    "get_requested_value_agent",
    "outstanding_balance_agent",
    "policy_agent",
    "user_profile_agent",
    "check_equity_agent",
    "final_decision_agent",
]


def walk(agent):
  """Yields the agent and all of its descendants."""
  yield agent
  for sub_agent in agent.sub_agents:
    yield from walk(sub_agent)


def find(agent, name):
  for candidate in walk(agent):
    if candidate.name == name:
      return candidate
  raise AssertionError(f"no sub-agent named {name}")


def test_loan_root_agent_delegates_to_the_approval_workflow():
  assert loan_agent.root_agent.sub_agents == [loan.loan_approval_agent]


def test_approval_workflow_is_a_sequential_agent_containing_a_parallel_agent():
  workflow = loan.loan_approval_agent
  assert isinstance(workflow, SequentialAgent)
  parallel_stages = [a for a in workflow.sub_agents if isinstance(a, ParallelAgent)]
  assert len(parallel_stages) == 1
  assert isinstance(parallel_stages[0], ParallelAgent)


def test_approval_workflow_runs_the_steps_in_policy_order():
  names = [agent.name for agent in loan.loan_approval_agent.sub_agents]
  # The quota_pause_* agents (see PauseAgent) only wait between stages; with the
  # default LOAN_STAGE_PAUSE_SECONDS=0 they add no delay. The working stages keep
  # the policy order.
  working = [name for name in names if not name.startswith("quota_pause_")]
  assert working == [
      "get_requested_value_agent",
      "gather_information_agent",
      "total_value_agent",
      "check_equity_agent",
      "final_decision_agent",
  ]
  assert names == [
      "get_requested_value_agent",
      "quota_pause_after_request",
      "gather_information_agent",
      "quota_pause_after_gathering",
      "total_value_agent",
      "check_equity_agent",
      "final_decision_agent",
  ]


def test_all_required_sub_agents_exist_in_the_workflow():
  names = {agent.name for agent in walk(loan.loan_approval_agent)}
  assert set(LLM_SUB_AGENTS) | {"total_value_agent"} <= names


def test_parallel_stage_gathers_balances_policy_and_profile_at_once():
  parallel = find(loan.loan_approval_agent, "gather_information_agent")
  assert {a.name for a in parallel.sub_agents} == {
      "outstanding_balance_agent",
      "policy_agent",
      "user_profile_agent",
  }


@pytest.mark.parametrize("name", LLM_SUB_AGENTS)
def test_llm_sub_agents_store_results_with_output_key_and_schema(name: str):
  agent = find(loan.loan_approval_agent, name)
  assert isinstance(agent, LlmAgent)
  assert agent.output_key, f"{name} has no output_key"
  assert isinstance(agent.output_schema, type) and issubclass(
      agent.output_schema, BaseModel
  ), f"{name} has no pydantic output_schema"
  assert agent.instruction.strip() and "TODO" not in agent.instruction


def test_output_keys_are_distinct_and_match_the_state_constants():
  keys = [find(loan.loan_approval_agent, name).output_key for name in LLM_SUB_AGENTS]
  assert len(set(keys)) == len(keys)
  assert set(keys) == {
      loan.STATE_REQUESTED_LOAN,
      loan.STATE_OUTSTANDING_BALANCE,
      loan.STATE_POLICY_CRITERIA,
      loan.STATE_CUSTOMER_PROFILE,
      loan.STATE_EQUITY_CHECK,
      loan.STATE_LOAN_DECISION,
  }


def test_fact_finding_agents_use_the_right_tools():
  outstanding = find(loan.loan_approval_agent, "outstanding_balance_agent")
  assert [tool.name for tool in outstanding.tools] == ["get-total-outstanding-balance"]

  policy = find(loan.loan_approval_agent, "policy_agent")
  assert policy.tools == [loan.load_loan_policy]
  assert loan.load_loan_policy.__name__ == "load_loan_policy"

  profile = find(loan.loan_approval_agent, "user_profile_agent")
  assert profile.tools == [loan.load_customer_profile]

  equity = find(loan.loan_approval_agent, "check_equity_agent")
  assert equity.tools == [loan.ask_deposit_agent]
  # The equity prompt must read the computed minimum from the state.
  assert "{minimum_deposit_balance}" in equity.instruction


def test_policy_and_profile_prompts_load_the_pdfs_from_cloud_storage():
  policy_prompt = find(loan.loan_approval_agent, "policy_agent").instruction
  assert "load_loan_policy" in policy_prompt
  assert "Google Cloud Storage" in policy_prompt
  profile_prompt = find(loan.loan_approval_agent, "user_profile_agent").instruction
  assert "load_customer_profile" in profile_prompt
  assert "Google Cloud Storage" in profile_prompt
  assert "{requested_loan}" in policy_prompt


def test_final_decision_agent_has_the_guardrail_and_strict_rejection_rules():
  final = find(loan.loan_approval_agent, "final_decision_agent")
  assert final.after_model_callback == loan.enforce_decision_guardrail
  prompt = " ".join(final.instruction.lower().split())
  assert "loan officer will be contacting" in prompt
  assert "do not give any specific reason" in prompt
  assert "rating" in prompt
  assert "never mention the policy" in prompt


def test_total_value_agent_is_used_by_the_workflow_and_is_not_an_llm():
  total = find(loan.loan_approval_agent, "total_value_agent")
  assert isinstance(total, loan.TotalValueAgent)
  assert not isinstance(total, LlmAgent)


def test_deposit_and_loan_agents_do_not_import_each_other():
  """Cross-agent collaboration goes through A2A only (rubric requirement)."""
  pattern = re.compile(r"^\s*(?:from|import)\s+(deposit|loan|manager)\b", re.MULTILINE)
  for folder in ("deposit", "loan", "manager"):
    for path in (PROJECT_ROOT / folder).glob("*.py"):
      text = path.read_text(encoding="utf-8")
      for match in pattern.finditer(text):
        assert match.group(1) == folder, (
            f"{path} imports from the {match.group(1)} folder"
        )


def test_equity_check_reaches_the_deposit_agent_over_a2a():
  """The loan agent has no deposit tools; it only has the A2A question tool."""
  tool_names = {tool.name for tool in loan.loan_tools}
  assert not tool_names & {"list-accounts", "get-balance", "check-minimum-balance"}
  assert loan.ask_deposit_agent.__name__ == "ask_deposit_agent"
  assert loan.DEPOSIT_AGENT_URL == "http://localhost:8000/a2a/deposit"
