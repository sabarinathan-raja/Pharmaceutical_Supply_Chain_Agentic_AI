
import importlib
import inspect

import pytest

from backend.agents.agent_registry import AGENT_MODULES


EXPECTED_AGENTS = {
    "A01",
    "A02",
    "A03",
    "A04",
    "A05",
    "A06",
    "A07",
}


def test_all_seven_agents_are_registered():
    """Verify all seven domain agents are registered."""

    assert set(AGENT_MODULES.keys()) == EXPECTED_AGENTS


@pytest.mark.parametrize(
    "agent_id",
    sorted(EXPECTED_AGENTS),
)
def test_agent_module_can_be_imported(agent_id):
    """Verify each registered agent module imports successfully."""

    module_path = AGENT_MODULES[agent_id]

    module = importlib.import_module(module_path)

    assert module is not None


@pytest.mark.parametrize(
    "agent_id",
    sorted(EXPECTED_AGENTS),
)
def test_agent_has_callable_run_function(agent_id):
    """Verify every agent exposes a callable run function."""

    module_path = AGENT_MODULES[agent_id]

    module = importlib.import_module(module_path)

    assert hasattr(module, "run"), (
        f"{agent_id} does not expose a run() function"
    )

    assert callable(module.run), (
        f"{agent_id}.run is not callable"
    )


@pytest.mark.parametrize(
    "agent_id",
    sorted(EXPECTED_AGENTS),
)
def test_agent_run_accepts_payload(agent_id):
    """Verify run() accepts at least one positional argument."""

    module_path = AGENT_MODULES[agent_id]

    module = importlib.import_module(module_path)

    signature = inspect.signature(module.run)

    parameters = list(signature.parameters.values())

    accepts_payload = any(
        parameter.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            inspect.Parameter.VAR_POSITIONAL,
        )
        for parameter in parameters
    )

    assert accepts_payload, (
        f"{agent_id}.run() must accept a payload argument"
    )
