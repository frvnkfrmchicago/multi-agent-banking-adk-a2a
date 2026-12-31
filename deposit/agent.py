import os

from google.adk.agents import Agent
from google.adk.sessions import InMemorySessionService

from toolbox_core import ToolboxSyncClient

# Configure short-term session to use the in-memory service
session_service = InMemorySessionService()

# Read the instructions from a file in the same
# directory as this agent.py file.
script_dir = os.path.dirname(os.path.abspath(__file__))
instruction_file_path = os.path.join(script_dir, "agent-prompt.txt")
with open(instruction_file_path, "r") as f:
  instruction = f.read()

# Set up the tools that we will be using for the root agent.
#
# The tools are defined in deposit/tools.yaml and served by the MCP Database
# Toolbox server, which must already be running (see README.md). The server
# holds the database credentials; this agent only needs the server's URL, which
# comes from the environment (TOOLBOX_URL in .env-sample, default port 5001).
toolbox_url = os.environ.get("TOOLBOX_URL", "http://127.0.0.1:5001")
print(f"Connecting to Toolbox at {toolbox_url}")
db_client = ToolboxSyncClient( toolbox_url )

# Each tool below is loaded from the Toolbox server by the name it has in
# tools.yaml. They are all read-only queries against the deposit database.
list_accounts_tool = db_client.load_tool("list-accounts")
get_balance_tool = db_client.load_tool("get-balance")
get_transactions_tool = db_client.load_tool("get-transactions")
check_minimum_balance_tool = db_client.load_tool("check-minimum-balance")

tools = [
  # Lists the customer's deposit accounts (type and balance).
  list_accounts_tool,
  # Balance of one named account, e.g. "vacation" or "primary".
  get_balance_tool,
  # Most recent transactions of one named account.
  get_transactions_tool,
  # True/false check used by the Loan Agent (over A2A) during a loan approval:
  # "is the total deposit balance above this value?". It never reveals the total.
  check_minimum_balance_tool,
]

# Use the Gemini 3.8 Flash model since it performs quickly
# and handles the processing well.
# BANK_MODEL lets the lab override the model without editing the code. The VM Lab run
# used BANK_MODEL=gemini-3.5-flash-lite: the lab project's per-minute input-token
# quota for gemini-3.8-flash was too low for the approval workflow and answered 429.
model = os.environ.get("BANK_MODEL", "gemini-3.8-flash")

# Create our agent
root_agent = Agent(
    name="deposit",
    model=model,
    description=(
        "Deposit account agent for Example National Bank. Answers questions"
        " about deposit accounts such as checking, savings, vacation or primary"
        " accounts: individual balances and recent transactions. It can confirm"
        " whether the total deposit balance is above a requested value without"
        " ever revealing the total."
    ),
    instruction=instruction,
    tools=tools,
)
