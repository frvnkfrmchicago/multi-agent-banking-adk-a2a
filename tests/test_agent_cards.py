"""(c) All three agent cards parse, are valid A2A cards, and advertise skills."""

from __future__ import annotations

import json

import pytest
from a2a.types import AgentCard, AgentSkill

from conftest import PROJECT_ROOT

AGENTS = ("deposit", "loan", "manager")


def load_card(folder: str) -> dict:
  return json.loads((PROJECT_ROOT / folder / "agent.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("folder", AGENTS)
def test_agent_card_has_name_url_description_and_skills(folder: str):
  card = load_card(folder)
  assert card["name"] == folder
  assert card["url"] == f"http://localhost:8000/a2a/{folder}"
  assert card["description"].strip()
  assert len(card["skills"]) >= 1
  for skill in card["skills"]:
    for field in ("id", "name", "description", "tags"):
      assert skill[field], f"{folder} skill missing {field}"


@pytest.mark.parametrize("folder", AGENTS)
def test_agent_card_is_a_valid_a2a_agent_card(folder: str):
  """``adk web --a2a`` loads each card with ``AgentCard(**json)``; it must validate."""
  card = AgentCard.model_validate(load_card(folder))
  assert isinstance(card, AgentCard)
  assert card.url == f"http://localhost:8000/a2a/{folder}"
  assert card.capabilities is not None
  assert all(isinstance(skill, AgentSkill) for skill in card.skills)


def test_agent_card_urls_match_where_adk_web_serves_the_agents():
  """``adk web --a2a`` serves every <folder>/agent.json at /a2a/<folder>."""
  for folder in AGENTS:
    assert load_card(folder)["url"].endswith(f"/a2a/{folder}")


def test_deposit_card_advertises_the_minimum_balance_check_skill():
  skills = {skill["id"] for skill in load_card("deposit")["skills"]}
  assert "check_minimum_balance" in skills


def test_loan_card_advertises_the_loan_approval_skill():
  skills = {skill["id"] for skill in load_card("loan")["skills"]}
  assert "loan_approval" in skills


def test_manager_card_advertises_routing_and_general_information_skills():
  skills = {skill["id"] for skill in load_card("manager")["skills"]}
  assert {"route_deposit", "route_loan", "general_bank_info"} <= skills
