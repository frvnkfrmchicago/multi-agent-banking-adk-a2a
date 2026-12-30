"""(d) The manager connects to the deposit and loan agents with RemoteA2aAgent."""

from __future__ import annotations

import json

import manager.agent as manager_agent
from conftest import PROJECT_ROOT
from google.adk.agents.remote_a2a_agent import AGENT_CARD_WELL_KNOWN_PATH, RemoteA2aAgent


def test_manager_root_agent_has_two_remote_a2a_sub_agents():
  sub_agents = manager_agent.root_agent.sub_agents
  assert len(sub_agents) == 2
  assert all(isinstance(agent, RemoteA2aAgent) for agent in sub_agents)
  assert {agent.name for agent in sub_agents} == {"deposit", "loan"}


def test_remote_a2a_agents_point_at_the_department_agent_cards():
  by_name = {agent.name: agent for agent in manager_agent.root_agent.sub_agents}
  # RemoteA2aAgent keeps the URL it was given until it resolves the card on
  # first use (no network at construction), stored in this private attribute.
  assert by_name["deposit"]._agent_card_source == manager_agent.deposit_agent_card_url
  assert by_name["loan"]._agent_card_source == manager_agent.loan_agent_card_url


def test_agent_card_urls_follow_the_well_known_path_of_the_installed_a2a_sdk():
  assert manager_agent.deposit_agent_card_url == (
      f"http://localhost:8000/a2a/deposit{AGENT_CARD_WELL_KNOWN_PATH}"
  )
  assert manager_agent.loan_agent_card_url == (
      f"http://localhost:8000/a2a/loan{AGENT_CARD_WELL_KNOWN_PATH}"
  )
  assert AGENT_CARD_WELL_KNOWN_PATH.startswith("/.well-known/")


def test_card_urls_match_the_urls_in_the_department_agent_cards():
  for agent_name, url in (
      ("deposit", manager_agent.deposit_agent_card_url),
      ("loan", manager_agent.loan_agent_card_url),
  ):
    card = json.loads((PROJECT_ROOT / agent_name / "agent.json").read_text())
    assert url == card["url"] + AGENT_CARD_WELL_KNOWN_PATH


def test_remote_agent_descriptions_tell_the_manager_when_to_route():
  by_name = {agent.name: agent for agent in manager_agent.root_agent.sub_agents}
  assert "deposit" in by_name["deposit"].description.lower()
  assert "loan" in by_name["loan"].description.lower()
