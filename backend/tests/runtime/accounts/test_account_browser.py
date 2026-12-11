"""以本地 API、真 PostgreSQL 與 production frontend 驗證帳號隔離；不啟動模型。

對象：帳號介面 → runtime.api.app → 帳號登入及教材授權。
"""

import runtime.api.app as api_app
from backend.tests.browser_e2e_runner import PORT, local_api, main as run_browser
from backend.tests.product_fixtures import closed_loop

import pytest


pytestmark = pytest.mark.integration


def test_account_browser_with_real_api_and_database(closed_loop, monkeypatch):
    learner, source, settings, structure, dsn, _ = closed_loop
    monkeypatch.setattr(api_app, "runtime_binding", lambda _: {})
    app = api_app.create_app(
        api_app.ApiSettings(
            profile="local",
            public_origin=f"http://127.0.0.1:{PORT}",
            secure_cookie=False,
            local_config=settings,
            dsn=dsn,
        )
    )
    monkeypatch.setenv("STUDYDY_E2E_ACCOUNT_LEARNER", str(learner.learner_id))
    monkeypatch.setenv("STUDYDY_E2E_ACCOUNT_MATERIAL", str(source.material_id))
    monkeypatch.setenv("STUDYDY_E2E_ACCOUNT_RUN", structure["run_id"])
    monkeypatch.setenv("STUDYDY_E2E_ACCOUNT_REVISION", structure["revision"])
    monkeypatch.setenv("STUDYDY_E2E_ACCOUNT_ARTIFACT", str(source.artifact_id))
    with local_api(app):
        assert run_browser("e2e/api/account/accounts.spec.ts") == 0
