
from typing import Callable, Any

from backend.domain.schemas.agent_contract import (
    AgentInput,
    AgentOutput
)


AgentFunction = Callable[[dict[str, Any]], Any]


class AgentRunner:

    def __init__(self):

        self.registry: dict[str, AgentFunction] = {}

    def register(
        self,
        agent_name: str,
        agent_function: AgentFunction
    ):

        self.registry[agent_name] = agent_function

    def run(
        self,
        agent_name: str,
        agent_input: AgentInput
    ) -> AgentOutput:

        if agent_name not in self.registry:

            raise ValueError(
                f"Agent not registered: {agent_name}"
            )

        function = self.registry[agent_name]

        raw_result = function(
            agent_input.model_dump()
        )

        if isinstance(raw_result, AgentOutput):
            return raw_result

        if not isinstance(raw_result, dict):

            raise TypeError(
                f"{agent_name} must return a dictionary or AgentOutput"
            )

        return AgentOutput.model_validate(raw_result)


agent_runner = AgentRunner()
