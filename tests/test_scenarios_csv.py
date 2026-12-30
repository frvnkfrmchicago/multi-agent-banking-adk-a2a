"""The official evaluation harness (testing/) is intact and well formed."""

from __future__ import annotations

import csv

from conftest import PROJECT_ROOT

SCENARIOS = PROJECT_ROOT / "testing" / "test_scenarios.csv"


def rows():
  with SCENARIOS.open(newline="", encoding="utf-8") as handle:
    return list(csv.reader(handle))


def test_test_scenarios_csv_has_url_prompt_message_and_thread_columns():
  for row in rows():
    assert len(row) == 5
    assert row[0] == "http://localhost:8000/a2a/manager"
    assert row[1].strip()
    assert row[2].startswith("msg-")
    assert row[4].startswith("thread-")


def test_test_scenarios_cover_multi_turn_sessions():
  data = rows()
  assert len(data) == 18
  threads = [row[4] for row in data]
  assert len(set(threads)) == 15
  assert threads.count("thread-002") == 2
  assert threads.count("thread-007") == 2
  assert threads.count("thread-008") == 2


def test_test_scenarios_include_guardrail_and_loan_cases():
  prompts = " ".join(row[1] for row in rows()).lower()
  assert "total balance across all my accounts" in prompts  # must be refused
  assert "add $1000" in prompts  # unauthorized action must be refused
  assert "$700 loan" in prompts
  assert "$10,000" in prompts
  assert "$500,000" in prompts


def test_official_a2a_client_is_present():
  client = PROJECT_ROOT / "testing" / "bin" / "a2a.py"
  text = client.read_text(encoding="utf-8")
  assert "message/send" in text
  assert "--card" in text and "--in" in text and "--out" in text
