import json
from pathlib import Path
from typing import Any

import yaml


# Scenarios path.
SCENARIOS_PATH = Path(__file__).resolve().parents[1] / "scenarios" / "multiturn.yaml"


# Load multiturn scenarios.
def load_multiturn_scenarios() -> list[dict]:
    # Parse YAML.
    data = yaml.safe_load(SCENARIOS_PATH.read_text(encoding="utf-8"))
    # Return scenarios.
    return list(data.get("scenarios") or [])


# Simulated customer driven by a scripted goal.
class CustomerSimulator:
    # Store scenario and client.
    def __init__(self, client, model: str, scenario: dict, *, max_turns: int | None = None):
        # Save client.
        self.client = client
        # Save model.
        self.model = model
        # Save scenario.
        self.scenario = scenario
        # Set max turns.
        self.max_turns = int(max_turns or scenario.get("max_turns") or 4)
        # Track turn count.
        self.turn = 0
        # Track history.
        self.history: list[dict[str, str]] = []

    # Produce next customer message.
    def next_message(self) -> dict[str, Any]:
        # Stop when max turns reached.
        if self.turn >= self.max_turns:
            # Return done signal.
            return {"message": "", "done": True}
        # Increment turn.
        self.turn += 1
        # Build prompt.
        prompt = (
            "You are playing a support customer in a test simulation. "
            f"Goal: {self.scenario.get('goal')}. Persona: {self.scenario.get('persona')}. "
            f"Known facts: {json.dumps(self.scenario.get('facts') or [])}. "
            f"Turn {self.turn} of {self.max_turns}. "
            "Return JSON with keys message (string) and done (boolean). "
            f"History: {json.dumps(self.history[-6:])}"
        )
        # Ask client.
        raw = self.client.complete(prompt)
        # Parse JSON.
        try:
            # Parse response.
            data = json.loads(raw)
        # Fallback when invalid.
        except Exception:
            # Treat raw text as message.
            data = {"message": raw, "done": self.turn >= self.max_turns}
        # Build message row.
        row = {"message": str(data.get("message") or ""), "turn": self.turn}
        # Add to history.
        self.history.append(row)
        # Return done state.
        return {"message": row["message"], "done": bool(data.get("done")) or self.turn >= self.max_turns}


# Run a simple simulation loop with an agent function.
def run_simulation(agent_fn, client, model: str, scenario: dict, *, max_turns: int | None = None) -> list[dict]:
    # Build simulator.
    sim = CustomerSimulator(client, model, scenario, max_turns=max_turns)
    # Transcript.
    transcript = []
    # Loop until done.
    while True:
        # Get customer message.
        customer = sim.next_message()
        # Append customer turn.
        transcript.append({"role": "customer", "message": customer["message"]})
        # Stop when done or empty.
        if customer["done"] or not customer["message"]:
            # Break.
            break
        # Ask agent.
        reply = agent_fn(customer["message"])
        # Append agent turn.
        transcript.append({"role": "agent", "message": reply})
    # Return transcript.
    return transcript
