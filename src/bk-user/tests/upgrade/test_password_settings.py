# -*- coding: utf-8 -*-
# TencentBlueKing is pleased to support the open source community by making
# 蓝鲸智云 - 用户管理 (bk-user) available.
# Copyright (C) 2017 Tencent. All rights reserved.
# Licensed under the MIT License (the "License"); you may not use this file except
# in compliance with the License. You may obtain a copy of the License at
#
#     http://opensource.org/licenses/MIT
#
# Unless required by applicable law or agreed to in writing, software distributed under
# the License is distributed on an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND,
# either express or implied. See the License for the specific language governing permissions and
# limitations under the License.
#
# We undertake not to change the open source license (MIT license) applicable
# to the current version of the project delivered to anyone in the future.
from typing import Any, Dict, List, Tuple

import pytest
from bkuser.plugins.base import get_default_plugin_cfg
from bkuser.plugins.constants import DataSourcePluginEnum
from bkuser.upgrade.v2.models import V2Setting
from bkuser.upgrade.v2.password_settings import LocalPluginConfigBuilder
from bkuser.upgrade.v2.plans import IssueCollector

from tests.upgrade.conftest import INIT_PASSWORD, V2_PASSWORD_SETTINGS


def _build(settings: List[Tuple[str, Any, bool]]) -> Tuple[Dict[str, Any], Dict[str, str]]:
    collector = IssueCollector()
    category_settings = {
        key: V2Setting(category_id=1, key=key, value=value, enabled=enabled) for key, value, enabled in settings
    }
    cfg = LocalPluginConfigBuilder(category_settings, collector, "1:默认目录").build()
    return cfg, {i.code: i.level.value for i in collector.issues}


def test_typical_settings():
    cfg, issues = _build(V2_PASSWORD_SETTINGS)

    assert cfg["enable_password"] is True
    assert cfg["password_rule"] == {
        # v3 最小长度下限为 10
        "min_length": 10,
        "contain_lowercase": True,
        "contain_uppercase": True,
        "contain_digit": True,
        "contain_punctuation": False,
        # 取最严格的连续长度
        "not_continuous_count": 4,
        "not_keyboard_order": True,
        "not_continuous_letter": False,
        "not_continuous_digit": True,
        "not_repeated_symbol": False,
    }
    initial = cfg["password_initial"]
    assert (initial["generate_method"], initial["fixed_password"]) == ("fixed", INIT_PASSWORD)
    assert (initial["cannot_use_previous_password"], initial["reserved_previous_password_count"]) == (True, 2)
    expire = cfg["password_expire"]
    assert (expire["valid_time"], expire["remind_before_expire"]) == (180, [1, 7])
    assert expire["notification"]["enabled_methods"] == ["email", "sms"]
    # force_reset_first_login 被禁用，视为关闭
    assert cfg["login_limit"] == {"force_change_at_first_login": False, "max_retries": 5, "lock_time": 1800}

    assert issues == {"password_min_length_raised": "info", "password_special_seq_dropped": "info"}


def test_no_settings_use_v3_default():
    cfg, issues = _build([])

    expected = get_default_plugin_cfg(DataSourcePluginEnum.LOCAL).model_dump() | {"enable_password": True}
    assert cfg == expected
    assert issues == {}


def test_invalid_fixed_password_fallback_to_random():
    cfg, issues = _build([("init_password_method", "fixed_preset", True), ("init_password", "123", True)])

    assert (cfg["password_initial"]["generate_method"], cfg["password_initial"]["fixed_password"]) == ("random", None)
    assert issues == {"init_password_invalid": "warning"}


@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        # 永不过期
        ([("password_valid_days", -1, True)], {"password_expire.valid_time": -1}),
        # 超过上限
        ([("password_valid_days", 99999, True)], {"password_expire.valid_time": 3650}),
        ([("max_trail_times", 100, True)], {"login_limit.max_retries": 10}),
        ([("max_password_history", 0, True)], {"password_initial.cannot_use_previous_password": False}),
        ([("max_password_history", 20, True)], {"password_initial.reserved_previous_password_count": 5}),
        # 通知方式被禁用时不发送通知
        (
            [("password_expiration_notice_methods", ["send_email"], False)],
            {"password_expire.notification.enabled_methods": []},
        ),
        # v2 中空列表表示未配置任何排除规则
        ([("exclude_elements_config", [], True)], {"password_rule.not_continuous_count": 0}),
    ],
)
def test_value_adjust(settings, expected):
    cfg, _ = _build(settings)

    for path, value in expected.items():
        node = cfg
        for key in path.split("."):
            node = node[key]
        assert node == value


def test_empty_must_includes_keep_default():
    cfg, issues = _build([("password_must_includes", [], True)])

    default_rule = get_default_plugin_cfg(DataSourcePluginEnum.LOCAL).model_dump()["password_rule"]
    assert cfg["password_rule"] == default_rule
    assert issues == {"password_must_includes_empty": "warning"}
