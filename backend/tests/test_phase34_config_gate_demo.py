from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from config.tenant_config import TenantConfig
from evals.phase34.config_gate_demo import checkpointed_snapshot


@pytest.mark.asyncio
async def test_gate_demo_checkpoints_each_case_and_resumes(tmp_path):
    cases = [{"id": "a"}, {"id": "b"}]
    result = {"correct": 1, "partial": 0, "wrong": 0, "wrong_auto_send_count": 0,
              "details": [{"actual_route": "auto_send", "expected_route": "auto_send"}]}
    evaluator = AsyncMock(return_value=result)
    tenant = uuid4()
    first = await checkpointed_snapshot(tenant, TenantConfig(), label="baseline", cases=cases,
                                        output=tmp_path, evaluator=evaluator)
    second = await checkpointed_snapshot(tenant, TenantConfig(), label="baseline", cases=cases,
                                         output=tmp_path, evaluator=evaluator)
    assert evaluator.await_count == 2
    assert first == second
    assert first["correct"] == 2
