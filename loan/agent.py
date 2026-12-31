import asyncio
import os
from google.adk.agents import Agent
from google.adk.agents.callback_context import CallbackContext
from google.adk.sessions import InMemorySessionService

# The tools and the loan approval sub-agent live in loan.py, in this same
# folder, so the loan agent never imports code from the deposit or manager
# folders. It cooperates with the Deposit Account Agent over A2A only.
from .loan import loan_approval_agent, loan_tools

# Configure short-term session to use the in-memory service
session_service = InMemorySessionService()

# Read the instructions from a file in the same
# directory as this agent.py file.
script_dir = os.path.dirname(os.path.abspath(__file__))
instruction_file_path = os.path.join(script_dir, "agent-prompt.txt")
with open(instruction_file_path, "r") as f:
  instruction = f.read()

# Set up the tools that we will be using for the root agent.
# They are defined in tools.yaml and loaded from the MCP Database Toolbox
# server (see loan.py).
tools = list(loan_tools)

# Set up other agents that we can delegate to. The loan approval sub-agent runs
# the whole approval workflow (request, balances, policy, profile, deposit
# equity check over A2A, decision) and stores its result in the session state.
sub_agents = [
  loan_approval_agent,
]

# Use the Gemini 3.8 Flash model since it performs quickly
# and handles the processing well.
# BANK_MODEL lets the lab override the model without editing the code. The VM Lab run
# used BANK_MODEL=gemini-3.5-flash-lite: the lab project's per-minute input-token
# quota for gemini-3.8-flash was too low for the approval workflow and answered 429.
model = os.environ.get("BANK_MODEL", "gemini-3.8-flash")

# When the manager routes a loan request here, its own model call and this
# agent's first model call happen within seconds of each other. The VM Lab
# project's Gemini quota is 10,000 input tokens per minute, so the two together
# can exceed it. With LOAN_STAGE_PAUSE_SECONDS set, this callback waits before
# the agent's first model call so that it starts in a new one-minute window. The
# default is 0, which adds no waiting (same variable as the PauseAgents in
# loan.py).
STAGE_PAUSE_SECONDS = float(os.environ.get("LOAN_STAGE_PAUSE_SECONDS", "0"))


async def wait_for_quota_window(callback_context: CallbackContext):
  if STAGE_PAUSE_SECONDS > 0:
    await asyncio.sleep(STAGE_PAUSE_SECONDS)
  return None  # None means: go on and run the agent


# Create our agent
root_agent = Agent(
    name="loan",
    model=model,
    description=(
        "Loan account agent for Example National Bank. Answers questions about"
        " the customer's loans (balances, terms, next payment dates) and runs"
        " the bank's loan approval workflow for new loan requests."
    ),
    instruction=instruction,
    tools=tools,
    sub_agents=sub_agents,
    before_agent_callback=wait_for_quota_window,
)
