"""(a) Every agent package imports to a root_agent whose prompt comes from its file."""

from __future__ import annotations

import os

import deposit.agent as deposit_agent
import loan.agent as loan_agent
import manager.agent as manager_agent
from conftest import PROJECT_ROOT


def read_prompt(folder: str, file_name: str) -> str:
  return (PROJECT_ROOT / folder / file_name).read_text(encoding="utf-8")


def tool_names(tools) -> list[str]:
  return [getattr(tool, "name", getattr(tool, "__name__", str(tool))) for tool in tools]


# --- deposit ---------------------------------------------------------------
def test_deposit_root_agent_uses_prompt_file():
  assert deposit_agent.root_agent.name == "deposit"
  assert deposit_agent.root_agent.instruction == read_prompt(
      "deposit", "agent-prompt.txt"
  )
  assert "TODO" not in deposit_agent.root_agent.instruction


def test_deposit_prompt_has_total_balance_guardrail():
  prompt = deposit_agent.root_agent.instruction.lower()
  assert "never reveal the total balance" in prompt
  assert "across all" in prompt
  # The guardrail must also cover roundabout requests and the workaround tool.
  assert "check-minimum-balance" in prompt
  assert "never add, move, or withdraw" in prompt


def test_deposit_prompt_describes_every_tool():
  prompt = deposit_agent.root_agent.instruction
  for tool in ("list-accounts", "get-balance", "get-transactions", "check-minimum-balance"):
    assert tool in prompt


def test_deposit_agent_includes_all_tools_in_its_tool_list():
  names = tool_names(deposit_agent.root_agent.tools)
  assert names == [
      "list-accounts",
      "get-balance",
      "get-transactions",
      "check-minimum-balance",
  ]


# --- loan ------------------------------------------------------------------
def test_loan_root_agent_uses_prompt_file():
  assert loan_agent.root_agent.name == "loan"
  assert loan_agent.root_agent.instruction == read_prompt("loan", "agent-prompt.txt")
  assert "TODO" not in loan_agent.root_agent.instruction


def test_loan_prompt_describes_tools_and_the_approval_handoff():
  prompt = loan_agent.root_agent.instruction
  for tool in (
      "list-loans",
      "get-outstanding-balance",
      "get-loan-details",
      "get-next-payment-date",
      "get-total-outstanding-balance",
  ):
    assert tool in prompt
  assert "loan_approval_agent" in prompt
  # The root agent must relay decisions verbatim and never add reasons.
  assert "exactly as" in prompt.lower()
  assert "never add reasons" in prompt.lower()


def test_loan_agent_includes_all_tools_in_its_tool_list():
  names = tool_names(loan_agent.root_agent.tools)
  assert names == [
      "list-loans",
      "get-outstanding-balance",
      "get-loan-details",
      "get-next-payment-date",
      "get-total-outstanding-balance",
  ]


# --- manager ---------------------------------------------------------------
def test_manager_root_agent_uses_prompt_file():
  assert manager_agent.root_agent.name == "manager"
  assert manager_agent.root_agent.instruction == read_prompt(
      "manager", "agent-prompt.txt"
  )
  assert "TODO" not in manager_agent.root_agent.instruction


def test_manager_prompt_has_routing_instructions_for_deposit_and_loan():
  prompt = manager_agent.root_agent.instruction.lower()
  assert '"deposit" agent' in prompt
  assert '"loan" agent' in prompt
  assert "hand off" in prompt


def test_manager_prompt_answers_general_questions_itself():
  prompt = manager_agent.root_agent.instruction.lower()
  assert "answer yourself" in prompt
  for topic in ("hours", "contact", "services"):
    assert topic in prompt


def test_manager_has_no_tools_of_its_own():
  assert manager_agent.root_agent.tools == []


# --- toolbox loading -------------------------------------------------------
def test_agents_load_tools_through_toolbox_client_using_env_url(fake_toolbox_clients):
  expected_url = os.environ.get("TOOLBOX_URL", "http://127.0.0.1:5001")
  assert expected_url == "http://127.0.0.1:5001"
  assert len(fake_toolbox_clients) == 2  # one for deposit, one for loan
  assert {client.url for client in fake_toolbox_clients} == {expected_url}
  loaded = {name for client in fake_toolbox_clients for name in client.loaded_tools}
  assert loaded == {
      "list-accounts",
      "get-balance",
      "get-transactions",
      "check-minimum-balance",
      "list-loans",
      "get-outstanding-balance",
      "get-loan-details",
      "get-next-payment-date",
      "get-total-outstanding-balance",
  }
