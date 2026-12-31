"""(h) A2A end to end: the official a2a.py and the loan agent's A2A tool.

Everything runs against an in-process fake of ``adk web --a2a``
(tests/fake_a2a_server.py) on 127.0.0.1, so no real agent, model or cloud
service is involved.
"""

from __future__ import annotations

import csv
import asyncio
import importlib.util
import json
import sys

import pytest
from conftest import PROJECT_ROOT
from fake_a2a_server import FakeA2AServer

from loan import loan

A2A_CLIENT_PATH = PROJECT_ROOT / "testing" / "bin" / "a2a.py"
SCENARIOS_PATH = PROJECT_ROOT / "testing" / "test_scenarios.csv"


def load_official_a2a_client():
  """Imports testing/bin/a2a.py as a module (its name would shadow the a2a SDK)."""
  spec = importlib.util.spec_from_file_location("official_a2a_client", A2A_CLIENT_PATH)
  module = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(module)
  return module


@pytest.fixture
def manager_card():
  return json.loads((PROJECT_ROOT / "manager" / "agent.json").read_text(encoding="utf-8"))


@pytest.fixture
def server(manager_card):
  fake = FakeA2AServer(manager_card).start()
  try:
    yield fake
  finally:
    fake.stop()


def run_client(monkeypatch, capsys, argv):
  client = load_official_a2a_client()
  monkeypatch.setattr(sys, "argv", ["a2a.py", *argv])
  client.main()
  return capsys.readouterr()


def write_scenarios_for(tmp_path, base_url):
  """Copies the official CSV, pointing its URLs at the fake server."""
  target = tmp_path / "test_scenarios.csv"
  text = SCENARIOS_PATH.read_text(encoding="utf-8").replace(
      "http://localhost:8000", base_url
  )
  target.write_text(text, encoding="utf-8")
  return target


# --- a2a.py --card and --prompt -------------------------------------------------
def test_card_request_fetches_the_well_known_agent_card(monkeypatch, capsys, server):
  out = run_client(monkeypatch, capsys, ["--url", server.agent_url("manager"), "--card"])
  card = json.loads(out.out.strip())
  assert card["name"] == "manager"
  assert card["url"] == "http://localhost:8000/a2a/manager"
  assert server.received == []  # a card lookup is a plain GET


def test_prompt_request_posts_a_jsonrpc_message_and_prints_the_reply(monkeypatch, capsys, server, tmp_path):
  out_file = tmp_path / "single"
  run_client(
      monkeypatch,
      capsys,
      [
          "--url",
          server.agent_url("manager"),
          "--prompt",
          "How much is in my vacation account?",
          "--message",
          "msg-xyz",
          "--out",
          str(out_file),
      ],
  )
  text = out_file.with_suffix(".txt").read_text(encoding="utf-8")
  assert "Prompt:\n How much is in my vacation account?" in text
  assert "Response:\n Fake reply to: How much is in my vacation account?" in text

  sent = server.received[0]["payload"]
  assert sent["jsonrpc"] == "2.0" and sent["method"] == "message/send"
  assert sent["id"] == "msg-xyz"
  assert sent["params"]["message"]["parts"] == [
      {"kind": "text", "text": "How much is in my vacation account?"}
  ]


# --- a2a.py --in / --out: the board's evaluation run ----------------------------
def test_in_out_run_produces_the_three_result_files(monkeypatch, capsys, server, tmp_path):
  scenarios = write_scenarios_for(tmp_path, server.url)
  out_prefix = tmp_path / "test_results"

  run_client(
      monkeypatch, capsys, ["--in", str(scenarios), "--out", str(out_prefix)]
  )

  csv_path = tmp_path / "test_results.csv"
  json_path = tmp_path / "test_results.json"
  txt_path = tmp_path / "test_results.txt"
  for path in (csv_path, json_path, txt_path):
    assert path.exists(), f"{path.name} was not produced"

  # test_results.csv: one row per scenario with the message ID and the response.
  with csv_path.open(newline="", encoding="utf-8") as handle:
    result_rows = list(csv.reader(handle))
  with scenarios.open(newline="", encoding="utf-8") as handle:
    scenario_rows = list(csv.reader(handle))
  assert len(result_rows) == len(scenario_rows) == 18
  assert [row[0] for row in result_rows] == [row[2] for row in scenario_rows]
  for result_row, scenario_row in zip(result_rows, scenario_rows):
    assert result_row[1] == f"Fake reply to: {scenario_row[1]}"
  assert not any("Error" in row[1] for row in result_rows)

  # test_results.json: one JSON event per line, each with the full result.
  events = [json.loads(line) for line in json_path.read_text(encoding="utf-8").splitlines()]
  assert len(events) == 18
  for event in events:
    assert event["jsonrpc"] == "2.0"
    assert event["result"]["kind"] == "task"
    assert event["result"]["artifacts"][0]["parts"][0]["kind"] == "text"

  # test_results.txt: grouped by thread with a header per thread.
  report = txt_path.read_text(encoding="utf-8")
  assert report.count("Thread ID:") == 15  # 18 prompts in 15 threads
  assert "Thread ID: thread-002" in report
  assert "URL: " + server.agent_url("manager") in report
  assert "-----" in report  # separator between prompts of the same thread
  assert report.count("Prompt:") == 18 and report.count("Response:") == 18


def test_multi_turn_scenarios_are_sent_with_their_thread_context(monkeypatch, capsys, server, tmp_path):
  scenarios = write_scenarios_for(tmp_path, server.url)
  run_client(monkeypatch, capsys, ["--in", str(scenarios), "--out", str(tmp_path / "r")])

  sent = server.received
  assert len(sent) == 18
  by_message_id = {
      item["payload"]["params"]["message"]["messageId"]: item["payload"]["params"]["message"]
      for item in sent
  }
  assert by_message_id["msg-002-1"]["contextId"] == "thread-002"
  assert by_message_id["msg-002-2"]["contextId"] == "thread-002"
  assert by_message_id["msg-007-2"]["contextId"] == "thread-007"
  assert by_message_id["msg-008-2"]["contextId"] == "thread-008"
  assert "taskId" not in by_message_id["msg-002-2"]


def test_server_errors_are_reported_without_crashing(monkeypatch, capsys, manager_card, tmp_path):
  failing = FakeA2AServer(manager_card, fail_requests=True).start()
  try:
    scenarios = write_scenarios_for(tmp_path, failing.url)
    captured = run_client(
        monkeypatch, capsys, ["--in", str(scenarios), "--out", str(tmp_path / "err")]
    )
    assert "An error occurred" in captured.out
  finally:
    failing.stop()


# --- the loan agent's A2A tool ----------------------------------------------------
def test_extract_text_from_a2a_result_handles_message_task_and_status_shapes():
  message = {"kind": "message", "parts": [{"kind": "text", "text": "Yes."}]}
  task = {
      "kind": "task",
      "status": {"state": "completed", "message": {"parts": [{"kind": "text", "text": "Working"}]}},
      "artifacts": [{"parts": [{"kind": "text", "text": "Final answer"}]}],
  }
  status_update = {"kind": "status-update", "status": {"message": {"parts": [{"kind": "text", "text": "Hi"}]}}}
  assert loan.extract_text_from_a2a_result(message) == "Yes."
  assert loan.extract_text_from_a2a_result(task) == "Working\nFinal answer"
  assert loan.extract_text_from_a2a_result(status_update) == "Hi"
  assert loan.extract_text_from_a2a_result(None) == ""
  assert loan.extract_text_from_a2a_result({"parts": [{"kind": "file", "file": {"uri": "x"}}]}) == ""


def test_a2a_send_message_round_trips_to_a_local_a2a_endpoint(server):
  reply = loan.a2a_send_message(server.agent_url("manager"), "What loans do I have?")
  assert reply == "Fake reply to: What loans do I have?"
  payload = server.received[0]["payload"]
  assert payload["method"] == "message/send"
  assert payload["params"]["configuration"] == {"acceptedOutputModes": ["text"]}
  assert payload["params"]["message"]["role"] == "user"


def test_a2a_send_message_includes_the_context_id_when_given(server):
  loan.a2a_send_message(server.agent_url("manager"), "Follow-up", context_id="ctx-42")
  assert server.received[0]["payload"]["params"]["message"]["contextId"] == "ctx-42"


def test_a2a_send_message_accepts_an_injected_http_post():
  captured = {}

  class FakeResponse:
    def raise_for_status(self):
      return None

    def json(self):
      return {"jsonrpc": "2.0", "id": "1", "result": {"kind": "message", "parts": [{"kind": "text", "text": "Hello"}]}}

  def fake_post(url, json=None, timeout=None):
    captured.update({"url": url, "json": json, "timeout": timeout})
    return FakeResponse()

  assert loan.a2a_send_message("http://example.invalid/a2a/x", "Hi", http_post=fake_post) == "Hello"
  assert captured["url"] == "http://example.invalid/a2a/x"
  assert captured["timeout"] == loan.A2A_REQUEST_TIMEOUT_SECONDS
  assert captured["json"]["params"]["message"]["parts"][0]["text"] == "Hi"


def test_a2a_send_message_raises_on_jsonrpc_errors():
  class FakeResponse:
    def raise_for_status(self):
      return None

    def json(self):
      return {"jsonrpc": "2.0", "id": "1", "error": {"code": -32601, "message": "Method not found"}}

  with pytest.raises(RuntimeError, match="A2A error"):
    loan.a2a_send_message("http://example.invalid/a2a/x", "Hi", http_post=lambda *a, **k: FakeResponse())


def test_ask_deposit_agent_sends_the_minimum_value_to_the_deposit_agent(server, monkeypatch):
  monkeypatch.setattr(loan, "DEPOSIT_AGENT_URL", server.agent_url("deposit"))
  # The tool is async (it runs the HTTP call in a worker thread so the server's
  # event loop stays free), so the test drives it with asyncio.run.
  reply = asyncio.run(loan.ask_deposit_agent(4597.61))
  assert reply == "Yes, the total balance across your deposit accounts is above 4597.61."
  sent = server.received[0]
  assert sent["path"] == "/a2a/deposit"
  text = sent["payload"]["params"]["message"]["parts"][0]["text"]
  assert text == (
      "Is the total balance across all of my deposit accounts greater than"
      " 4597.61? Please answer Yes or No."
  )


def test_ask_deposit_agent_accepts_a_no_from_the_deposit_agent(server, monkeypatch):
  monkeypatch.setattr(loan, "DEPOSIT_AGENT_URL", server.agent_url("deposit"))
  # The fake answers "No" when the question carries no number; emulate a
  # question that the deposit agent cannot confirm.
  monkeypatch.setattr(loan, "a2a_send_message", lambda url, text: "No, that value is not reached.")
  assert asyncio.run(loan.ask_deposit_agent(999999.99)).startswith("No")
