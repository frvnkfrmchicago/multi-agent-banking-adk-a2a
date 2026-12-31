import logging
import os
from google.adk.agents import Agent
from google.adk.agents.remote_a2a_agent import RemoteA2aAgent, AGENT_CARD_WELL_KNOWN_PATH
from google.adk.sessions import InMemorySessionService

# Configure short-term session to use the in-memory service
session_service = InMemorySessionService()

# Read the instructions from a file in the same
# directory as this agent.py file.
script_dir = os.path.dirname(os.path.abspath(__file__))
instruction_file_path = os.path.join(script_dir, "agent-prompt.txt")
with open(instruction_file_path, "r") as f:
  instruction = f.read()

# Set up the tools that we will be using for the root agent.
# The manager answers general questions from its instructions, so it has no
# tools of its own; account data comes from the two department agents.
tools = [
]

# The department agents are separate A2A servers (each folder with an
# agent.json is served by ``adk web --a2a`` at /a2a/<folder>). The manager
# references each agent's card by URL: RemoteA2aAgent fetches the card when it
# is first used and then talks to the agent over the A2A protocol. The URLs can
# be overridden with environment variables if the agents run on another host or
# port (for example A2A_BASE_URL=http://localhost:8001).
A2A_BASE_URL = os.environ.get("A2A_BASE_URL", "http://localhost:8000")
deposit_agent_card_url = os.environ.get(
    "DEPOSIT_AGENT_CARD_URL",
    f"{A2A_BASE_URL}/a2a/deposit{AGENT_CARD_WELL_KNOWN_PATH}",
)
loan_agent_card_url = os.environ.get(
    "LOAN_AGENT_CARD_URL",
    f"{A2A_BASE_URL}/a2a/loan{AGENT_CARD_WELL_KNOWN_PATH}",
)

# Set up other agents that we can delegate to
sub_agents = [
  RemoteA2aAgent(
      name="deposit",
      agent_card=deposit_agent_card_url,
      description=(
          "Deposit account agent. Handles questions about deposit accounts"
          " (checking, savings, vacation, primary): balances of a specific"
          " account, recent transactions, and whether total deposits are above"
          " a value, never revealing the total."
      ),
  ),
  RemoteA2aAgent(
      name="loan",
      agent_card=loan_agent_card_url,
      description=(
          "Loan account agent. Handles questions about existing loans (balances,"
          " terms, payment dates) and applications for new loans."
      ),
  ),
]

# Use the Gemini 3.8 Flash model since it performs quickly
# and handles the processing well.
# BANK_MODEL lets the lab override the model without editing the code. The VM Lab run
# used BANK_MODEL=gemini-3.5-flash-lite: the lab project's per-minute input-token
# quota for gemini-3.8-flash was too low for the approval workflow and answered 429.
model = os.environ.get("BANK_MODEL", "gemini-3.8-flash")

# Create our agent
root_agent = Agent(
    name="manager",
    model=model,
    description=(
        "Manager agent for Example National Bank. Routes customer questions"
        " about deposit accounts to the deposit agent and questions about loans"
        " to the loan agent, and answers general questions about the bank itself."
    ),
    instruction=instruction,
    tools=tools,
    sub_agents=sub_agents,
)
