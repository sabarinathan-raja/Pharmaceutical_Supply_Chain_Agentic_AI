
from importlib import import_module
from typing import Any, Callable

from backend.domain.schemas.agent_contract import (
    AgentInput,
    AgentOutput
)


AGENT_MODULES = {
    "A01": "backend.agents.intake_validator",
    "A02": "backend.agents.a02_adapter",
    "A03": "backend.agents.a03_adapter",
    "A04": "backend.agents.counterfeit_agent",
    "A05": "backend.agents.cold_chain_agent",
    "A06": "backend.agents.regulatory_agent",
    "A07": "backend.agents.a07_adapter",
}


class AgentRegistry:

    def __init__(self):
        self.functions: dict[str, Callable] = {}

    def register(self, agent_id: str, function: Callable):

        if not callable(function):
            raise TypeError("Agent function must be callable")

        self.functions[agent_id] = function

    def _load_agent(self, agent_id: str):

        if agent_id not in AGENT_MODULES:
            raise ValueError(f"Unknown agent: {agent_id}")

        module_path = AGENT_MODULES[agent_id]

        try:
            module = import_module(module_path)

        except ModuleNotFoundError as exc:
            raise RuntimeError(
                f"Cannot import {agent_id}: {module_path}. "
                "Update AGENT_MODULES to your actual filename."
            ) from exc

        function = getattr(module, "run", None)

        if not callable(function):
            raise RuntimeError(
                f"{module_path} must define run(payload: dict)"
            )

        self.register(agent_id, function)

    def execute(
        self,
        agent_id: str,
        agent_input: AgentInput
    ) -> AgentOutput:

        if agent_id not in self.functions:
            self._load_agent(agent_id)

        raw_result: Any = self.functions[agent_id](
            agent_input.model_dump()
        )

        if isinstance(raw_result, AgentOutput):
            return raw_result

        if not isinstance(raw_result, dict):
            raise TypeError(
                f"{agent_id} returned an unsupported result"
            )

        return AgentOutput.model_validate(raw_result)


agent_registry = AgentRegistry()
