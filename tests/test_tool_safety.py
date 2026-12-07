import pytest

from arvex.tools import Tier

from .fakes import FakeStream, tool_round, tool_use
from .test_tools import REFUSAL_REPLY, TOOL_FILLERS, Echo, Slow, collect, make, results_in


class Risky(Echo):
    def __init__(self, tier):
        super().__init__()
        self.tier = tier


@pytest.mark.parametrize("tier", [Tier.CONFIRM, Tier.STRONG, Tier.BLOCKED])
async def test_only_safe_tools_run(tier):
    risky = Risky(tier)
    client, brain = make([tool_round(tool_use("a", "echo", word="x")), ["No."]], risky)
    await collect(brain)
    assert risky.calls == []
    result = results_in(client.requests[1])[0]
    assert result["is_error"] and "not allowed" in result["content"]


async def test_union_type_in_schema_does_not_abort_the_reply():
    class Union(Echo):
        input_schema = {"type": "object", "properties": {"word": {"type": ["string", "null"]}}}

    client, brain = make([tool_round(tool_use("a", "echo", word="x")), ["Ok."]], Union())
    assert await collect(brain) == "Ok."


async def test_refusal_after_filler_still_speaks_refusal():
    client, brain = make([tool_round(tool_use("a", "slow")), FakeStream([], stop_reason="refusal")],
                         Slow(0.1), tool_filler_delay=0.02)
    assert await collect(brain) in {f + " " + REFUSAL_REPLY for f in TOOL_FILLERS}


async def test_ctx_cancelled_set_on_timeout():
    seen = []

    class Watch(Slow):
        name = "watch"

        async def run(self, args, ctx):
            seen.append(ctx)
            return await super().run(args, ctx)

    client, brain = make([tool_round(tool_use("a", "watch")), ["Ok."]], Watch(5, timeout=0.05))
    await collect(brain)
    assert seen[0].cancelled.is_set()
