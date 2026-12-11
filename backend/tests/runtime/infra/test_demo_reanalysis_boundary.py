"""外送前拒絕預算耗盡，不得把固定原因碼轉成可重試的連線錯誤。

對象：runtime.infra.semantic_service 的送出前預算檢查與 runtime.materials.maintenance_reanalysis 的維護命令。
環境：不需資料庫，維護狀態及 provider 由替身供應。
"""

import pytest

from runtime.infra.local_ai_config import read_local_ai_config_from_environment
from runtime.infra.semantic_service import SemanticServiceError, request_semantics


def test_exhausted_budget_never_reaches_provider(monkeypatch):
    import runtime.infra.semantic_service as service

    lock = read_local_ai_config_from_environment({})["runtime_lock"]
    sent = []
    monkeypatch.setattr(service, "_token_count", lambda *args: 100)
    monkeypatch.setattr(service, "_post", lambda *args, **kwargs: sent.append(args))

    def exhausted():
        raise SemanticServiceError("MATERIAL_MODEL_BUDGET_EXHAUSTED")

    with pytest.raises(SemanticServiceError, match="MATERIAL_MODEL_BUDGET_EXHAUSTED"):
        request_semantics(
            None,
            runtime_lock=lock,
            task="material_review",
            request={},
            response_schema={},
            before_request=exhausted,
        )
    assert sent == []


@pytest.mark.parametrize(
    ("flags", "state"),
    [
        pytest.param([], "not_started", id="status"),
        pytest.param(["--resume-once"], "pending", id="resume"),
    ],
)
def test_cli_status_and_resume_never_enqueue(monkeypatch, capsys, flags, state):
    import os
    from psycopg.conninfo import conninfo_to_dict
    import runtime.materials.maintenance_reanalysis as maintenance

    monkeypatch.setenv("POSTGRES_DB", "studydy_test")
    monkeypatch.setenv("POSTGRES_USER", "synthetic_user")
    monkeypatch.setenv("POSTGRES_PASSWORD", "synthetic_test_only")
    monkeypatch.setenv("STUDYDY_DATABASE_DSN", "")
    monkeypatch.delenv("STUDYDY_DATABASE_DSN", raising=False)
    monkeypatch.setattr("sys.argv", ["reanalyze-demo-material", *flags])
    config = {"runtime_lock": {}}
    monkeypatch.setattr(
        "runtime.infra.local_ai_config.read_local_ai_config_from_environment",
        lambda _: config,
    )
    resumed = []
    monkeypatch.setattr(maintenance, "resume_once", resumed.append)
    monkeypatch.setattr(
        maintenance, "enqueue", lambda *_: pytest.fail("CLI enqueued work")
    )

    def status():
        fields = conninfo_to_dict(os.environ["STUDYDY_DATABASE_DSN"])
        assert fields["host"] == "postgres"
        assert fields["dbname"] == "studydy_test"
        return {"state": state}

    monkeypatch.setattr(maintenance, "status", status)
    maintenance.main()
    assert resumed == ([config] if flags else [])
    assert capsys.readouterr().out.strip() == f'{{"state": "{state}"}}'
