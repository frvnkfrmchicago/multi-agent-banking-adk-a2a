"""(b) Both tools.yaml files parse and define every tool the rubric requires."""

from __future__ import annotations

import re

import pytest
import yaml

from conftest import PROJECT_ROOT

DEPOSIT_TOOLS = ["list-accounts", "get-balance", "get-transactions", "check-minimum-balance"]
LOAN_TOOLS = [
    "list-loans",
    "get-outstanding-balance",
    "get-loan-details",
    "get-next-payment-date",
    "get-total-outstanding-balance",
]
ENV_PLACEHOLDERS = ("${MYSQL_HOST}", "${MYSQL_USER}", "${MYSQL_PASSWORD}")


def load_yaml(folder: str) -> dict:
  return yaml.safe_load((PROJECT_ROOT / folder / "tools.yaml").read_text(encoding="utf-8"))


def test_deposit_tools_yaml_defines_account_balance_transaction_and_minimum_tools():
  data = load_yaml("deposit")
  tools = data["tools"]
  for name in DEPOSIT_TOOLS:
    assert name in tools, f"missing deposit tool {name}"
    assert tools[name]["kind"] == "mysql-sql"
    assert tools[name]["source"] == "deposit"
    assert tools[name]["description"].strip()
    assert tools[name]["statement"].strip()


def test_deposit_check_minimum_balance_takes_a_number_and_compares_the_sum():
  tool = load_yaml("deposit")["tools"]["check-minimum-balance"]
  parameters = tool["parameters"]
  assert [p["name"] for p in parameters] == ["minimum_value"]
  assert parameters[0]["type"] == "float"
  assert "SUM(balance) > ?" in " ".join(tool["statement"].split())


def test_loan_tools_yaml_defines_balance_terms_and_next_payment_tools():
  data = load_yaml("loan")
  tools = data["tools"]
  for name in LOAN_TOOLS:
    assert name in tools, f"missing loan tool {name}"
    assert tools[name]["kind"] == "mysql-sql"
    assert tools[name]["source"] == "loan"
    assert tools[name]["description"].strip()
    assert tools[name]["statement"].strip()
  assert "next_payment_date" in tools["get-next-payment-date"]["statement"]
  assert "terms" in tools["get-loan-details"]["statement"]
  assert "outstanding_balance" in tools["get-outstanding-balance"]["statement"]


def test_tool_statements_query_the_official_schema_tables():
  deposit = load_yaml("deposit")["tools"]
  for name in ("list-accounts", "get-balance", "check-minimum-balance"):
    assert re.search(r"FROM accounts\b", deposit[name]["statement"]), name
  assert re.search(r"FROM transactions t\b", deposit["get-transactions"]["statement"])
  assert "JOIN accounts a" in deposit["get-transactions"]["statement"]
  loan = load_yaml("loan")["tools"]
  for name in LOAN_TOOLS:
    assert re.search(r"FROM loans\b", loan[name]["statement"]), name


@pytest.mark.parametrize("folder", ["deposit", "loan"])
def test_database_connection_uses_environment_variables(folder: str):
  text = (PROJECT_ROOT / folder / "tools.yaml").read_text(encoding="utf-8")
  source = load_yaml(folder)["sources"]
  (source_name, config), = source.items()
  assert config["kind"] == "mysql"
  for placeholder in ENV_PLACEHOLDERS:
    assert placeholder in text, f"{folder}/tools.yaml must use {placeholder}"
  assert config["host"] == "${MYSQL_HOST}"
  assert config["user"] == "${MYSQL_USER}"
  assert config["password"] == "${MYSQL_PASSWORD}"
  assert config["database"] == "bank"
  # No hard-coded credentials anywhere in the file.
  assert not re.search(r"password:\s*(?!\$\{)\S", text)
  assert not re.search(r"host:\s*(?!\$\{)\S", text)


def test_tool_statements_only_read_data():
  """The bank's agents must never change balances: every statement is a SELECT."""
  for folder in ("deposit", "loan"):
    for name, tool in load_yaml(folder)["tools"].items():
      statement = " ".join(tool["statement"].split()).upper()
      assert statement.startswith("SELECT"), f"{folder}/{name} is not read-only"
      for forbidden in ("INSERT", "UPDATE", "DELETE", "DROP", "ALTER"):
        assert forbidden not in statement, f"{folder}/{name} contains {forbidden}"
