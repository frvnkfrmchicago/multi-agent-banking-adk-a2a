"""Shared pytest fixtures for the Multi-Agent Banking System.

The three agent modules (``deposit.agent``, ``loan.agent``, ``manager.agent``)
each create a ``toolbox_core.ToolboxSyncClient`` and load their database tools
from the MCP Database Toolbox server at import time, exactly as the course
starter does. The unit tests must run without that server, Cloud SQL, Vertex AI
or Google Cloud Storage, so this module replaces ``ToolboxSyncClient`` with a
fake *before* any agent module is imported. The fake records the URL it was
created with and hands out fake tools named after the entries in tools.yaml, so
the tests can still verify that every agent loads the right tools.
"""

from __future__ import annotations

import inspect
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
  sys.path.insert(0, str(PROJECT_ROOT))

import toolbox_core  # noqa: E402  (must be patched before the agent modules load)


class FakeToolboxTool:
  """Stands in for a ``ToolboxSyncTool`` loaded from the Toolbox server."""

  def __init__(self, name: str, description: str = ""):
    self.name = name
    self.__name__ = name
    self.__doc__ = description or f"Fake Toolbox tool {name}."
    self.__signature__ = inspect.Signature(
        parameters=[
            inspect.Parameter("account_type", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=str)
        ]
    )
    self.__annotations__ = {"account_type": str}
    self.calls: list[dict[str, Any]] = []

  def __call__(self, *args: Any, **kwargs: Any) -> str:
    self.calls.append(kwargs)
    return f"[fake result of {self.name}]"


class FakeToolboxSyncClient:
  """Stands in for ``toolbox_core.ToolboxSyncClient`` (no network)."""

  instances: list["FakeToolboxSyncClient"] = []

  def __init__(self, url: str, **kwargs: Any):
    self.url = url
    self.loaded_tools: list[str] = []
    FakeToolboxSyncClient.instances.append(self)

  def load_tool(self, name: str, *args: Any, **kwargs: Any) -> FakeToolboxTool:
    self.loaded_tools.append(name)
    return FakeToolboxTool(name)

  def load_toolset(self, name=None, *args: Any, **kwargs: Any) -> list[FakeToolboxTool]:
    return [FakeToolboxTool("list-accounts"), FakeToolboxTool("get-balance")]

  def close(self) -> None:
    pass


# Patch the client class on the real module so that the ``from toolbox_core
# import ToolboxSyncClient`` statements in the agent modules bind to the fake.
toolbox_core.ToolboxSyncClient = FakeToolboxSyncClient  # type: ignore[misc]


@pytest.fixture
def fake_toolbox_clients() -> list[FakeToolboxSyncClient]:
  """All fake Toolbox clients created while loading the agent modules."""
  return FakeToolboxSyncClient.instances


def make_state_dict(**values: Any) -> dict[str, Any]:
  """A session state dictionary pre-filled with the values given."""
  state = {}
  state.update(values)
  return state


def make_invocation_context(state: dict[str, Any] | None = None) -> SimpleNamespace:
  """A minimal stand-in for an ADK InvocationContext.

  The custom agents in loan/loan.py only use ``ctx.session.state``,
  ``ctx.invocation_id`` and ``ctx.branch``, so a simple namespace is enough.
  """
  return SimpleNamespace(
      session=SimpleNamespace(state=state if state is not None else {}),
      invocation_id="test-invocation-id",
      branch=None,
  )


def make_callback_context(state: dict[str, Any] | None = None) -> SimpleNamespace:
  """A minimal stand-in for an ADK CallbackContext (only ``.state`` is read)."""
  return SimpleNamespace(state=state if state is not None else {})
