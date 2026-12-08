"""验证开关开启和关闭时，登录响应中 Set-Cookie 的实际属性。"""

import runpy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import environ
import pytest
from django.contrib.auth.forms import AuthenticationForm
from django.test import RequestFactory

from bklogin.bkauth import actions


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("form_login", [False, True])
def test_login_cookie_lifetime(settings, enabled, form_login):
    settings.ENABLE_SESSION_TOKEN = enabled
    request = RequestFactory().get("/login/", HTTP_HOST="login.example.com")
    user = SimpleNamespace(username="alice", language="zh-hans")
    request.user = user
    user_or_form = user
    if form_login:
        user_or_form = AuthenticationForm()
        user_or_form.user_cache = user
    expire_time = datetime.now(timezone.utc) + timedelta(days=1)
    # 测试票据包含保留字符，用于检查原有编码行为是否发生回归。
    token = "test+token/with=padding"
    with patch.object(actions, "auth_login") as auth_login, patch.object(actions, "record_login_log") as record_log:
        with patch.object(actions, "get_bk_token", return_value=(token, expire_time)) as get_token:
            response = actions.login_success_response(request, user_or_form, "/console/", "test-app")

    assert response.status_code == 302
    assert response.url == "/console/"
    cookie = response.cookies[settings.BK_COOKIE_NAME]
    assert cookie.value == "test%2Btoken%2Fwith%3Dpadding"
    assert cookie["domain"] == settings.BK_COOKIE_DOMAIN
    assert cookie["path"] == "/"
    assert cookie["httponly"]
    assert not cookie["secure"]
    header = cookie.OutputString()
    if enabled:
        assert "expires=" not in header.lower()
        assert "max-age=" not in header.lower()
    else:
        assert cookie["expires"]
        assert 0 < int(cookie["max-age"]) <= settings.BK_COOKIE_AGE

    language_cookie = response.cookies[settings.LANGUAGE_COOKIE_NAME]
    assert language_cookie.value == user.language
    assert language_cookie["expires"]
    assert language_cookie["max-age"]
    auth_login.assert_called_once_with(request, user)
    record_log.assert_called_once_with(request, user.username, "test-app")
    get_token.assert_called_once_with(user.username)


@pytest.mark.parametrize(
    "value,expected",
    [(None, False), ("False", False), ("false", False), ("0", False), ("True", True), ("true", True), ("1", True)],
)
def test_environment_switch(monkeypatch, value, expected):
    # 使用测试占位值加载真实默认配置，避免读取开发环境的 .env 文件。
    env_values = {
        "DB_PREFIX": "LOGIN_TEST_DB",
        "LOGIN_TEST_DB_NAME": "unused",
        "LOGIN_TEST_DB_USER": "unused",
        "LOGIN_TEST_DB_PASSWORD": "unused",
        "LOGIN_TEST_DB_HOST": "localhost",
        "LOGIN_TEST_DB_PORT": "3306",
        "ENCRYPT_SECRET_KEY": "test-only-key",
        "BK_PAAS_SECRET_KEY": "test-only-key",
        "BK_LOGIN_PUBLIC_ADDR": "login.example.com",
        "BK_DOMAIN": "example.com",
        "ENABLE_PASSWORD_RSA_ENCRYPTED": "False",
    }
    for key, env_value in env_values.items():
        monkeypatch.setenv(key, env_value)
    env_key = "BK_LOGIN_ENABLE_SESSION_TOKEN"
    if value is None:
        monkeypatch.delenv(env_key, raising=False)
    else:
        monkeypatch.setenv(env_key, value)
    config_file = Path(__file__).parents[1] / "bklogin" / "config" / "default.py"
    with patch.object(environ.Env, "read_env"):
        config = runpy.run_path(str(config_file))
    assert config["ENABLE_SESSION_TOKEN"] is expected
