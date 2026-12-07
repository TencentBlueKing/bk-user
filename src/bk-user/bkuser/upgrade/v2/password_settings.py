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
"""v2 本地目录的密码设置 -> v3 本地数据源插件配置

v2 读取设置时：规则类设置项直接取值（不关心 enabled），开关类设置项被禁用则视为关闭，这里保持一致。
通知模板不迁移（v2 / v3 模板的占位符语法不同），使用 v3 默认模板。
"""

from typing import Any, Dict, List

from django.conf import settings
from pydantic import ValidationError

from bkuser.common.passwd import PasswordValidator
from bkuser.plugins.base import get_default_plugin_cfg
from bkuser.plugins.constants import DataSourcePluginEnum
from bkuser.plugins.local.constants import (
    MAX_LOCK_TIME,
    MAX_NOT_CONTINUOUS_COUNT,
    MAX_PASSWORD_LENGTH,
    MAX_PASSWORD_VALID_TIME,
    MAX_RESERVED_PREVIOUS_PASSWORD_COUNT,
    NEVER_EXPIRE_TIME,
    PASSWORD_MAX_RETRIES,
    NotificationMethod,
    PasswordGenerateMethod,
)
from bkuser.plugins.local.models import LocalDataSourcePluginConfig, PasswordRuleConfig
from bkuser.upgrade.v2.models import V2Setting
from bkuser.upgrade.v2.plans import IssueCollector

# v2 密码必须包含的字符集 -> v3 密码规则字段
_INCLUDE_ELEMENT_TO_RULE_FIELD = {
    "lower": "contain_lowercase",
    "upper": "contain_uppercase",
    "int": "contain_digit",
    "special": "contain_punctuation",
}

# v2 密码不允许连续出现的元素 -> v3 密码规则字段（v2 的 special_seq 在 v3 中没有对应项）
_EXCLUDE_ELEMENT_TO_RULE_FIELD = {
    "keyboard_seq": "not_keyboard_order",
    "alphabet_seq": "not_continuous_letter",
    "num_seq": "not_continuous_digit",
    "duplicate_char": "not_repeated_symbol",
}

# v2 通知方式 -> v3 通知方式
_NOTICE_METHOD_TO_NOTIFICATION_METHOD = {
    "send_email": NotificationMethod.EMAIL,
    "send_sms": NotificationMethod.SMS,
}


class LocalPluginConfigBuilder:
    """基于 v3 新建本地数据源时的默认配置（启用账密），用 v2 目录设置覆盖可映射的部分"""

    def __init__(self, category_settings: Dict[str, V2Setting], collector: IssueCollector, sample: str):
        self.settings = category_settings
        self.collector = collector
        self.sample = sample

    def build(self) -> Dict[str, Any]:
        cfg = self._default_config()
        self._apply_password_rule(cfg["password_rule"])
        self._apply_password_initial(cfg["password_initial"], cfg["password_rule"])
        self._apply_password_expire(cfg["password_expire"])
        self._apply_login_limit(cfg["login_limit"])

        try:
            return LocalDataSourcePluginConfig.model_validate(cfg).model_dump()
        except ValidationError as e:
            self.collector.warning(
                "password_settings_invalid",
                "v2 密码设置映射后不符合 v3 规则，将使用 v3 默认配置",
                f"{self.sample} {e}",
            )
            return self._default_config()

    @staticmethod
    def _default_config() -> Dict[str, Any]:
        cfg = get_default_plugin_cfg(DataSourcePluginEnum.LOCAL).model_dump()
        cfg["enable_password"] = True
        return cfg

    def _value(self, key: str) -> Any:
        s = self.settings.get(key)
        return s.value if s else None

    def _int_value(self, key: str) -> int | None:
        try:
            return int(self._value(key))
        except (TypeError, ValueError):
            return None

    def _switch_value(self, key: str) -> bool | None:
        """开关类设置：未配置返回 None，被禁用视为关闭"""
        s = self.settings.get(key)
        if s is None:
            return None
        return bool(s.enabled and s.value)

    def _apply_password_rule(self, rule: Dict[str, Any]):
        if (min_length := self._int_value("password_min_length")) is not None:
            if min_length < settings.MIN_PASSWORD_LENGTH:
                self.collector.info(
                    "password_min_length_raised",
                    f"v3 要求密码最小长度不小于 {settings.MIN_PASSWORD_LENGTH}，已调整",
                    f"{self.sample} ({min_length})",
                )
            rule["min_length"] = min(max(min_length, settings.MIN_PASSWORD_LENGTH), MAX_PASSWORD_LENGTH)

        includes = self._value("password_must_includes")
        if isinstance(includes, list):
            if any(e in _INCLUDE_ELEMENT_TO_RULE_FIELD for e in includes):
                for element, rule_field in _INCLUDE_ELEMENT_TO_RULE_FIELD.items():
                    rule[rule_field] = element in includes
            else:
                self.collector.warning(
                    "password_must_includes_empty", "v3 要求密码至少包含一种字符集，将使用 v3 默认规则", self.sample
                )

        excludes = self._value("exclude_elements_config")
        if isinstance(excludes, dict):
            self._apply_excludes(rule, excludes)

    def _apply_excludes(self, rule: Dict[str, Any], excludes: Dict[str, Any]):
        counts: List[int] = []
        for element, rule_field in _EXCLUDE_ELEMENT_TO_RULE_FIELD.items():
            rule[rule_field] = element in excludes
            if element in excludes:
                try:
                    counts.append(int(excludes[element]))
                except (TypeError, ValueError):
                    continue

        # v2 每个元素可以单独设置连续长度，v3 只有一个，取最严格（最小）的值
        rule["not_continuous_count"] = (
            min(max(min(counts), settings.MIN_NOT_CONTINUOUS_COUNT), MAX_NOT_CONTINUOUS_COUNT) if counts else 0
        )
        if not counts:
            for rule_field in _EXCLUDE_ELEMENT_TO_RULE_FIELD.values():
                rule[rule_field] = False

        if "special_seq" in excludes:
            self.collector.info(
                "password_special_seq_dropped", "v3 不支持「不允许连续特殊字符序」规则，已忽略", self.sample
            )

    def _apply_password_initial(self, initial: Dict[str, Any], rule: Dict[str, Any]):
        if (history := self._int_value("max_password_history")) is not None:
            initial["cannot_use_previous_password"] = history > 0
            initial["reserved_previous_password_count"] = min(max(history, 0), MAX_RESERVED_PREVIOUS_PASSWORD_COUNT)

        if self._value("init_password_method") != "fixed_preset":
            return

        # 固定初始密码需要满足映射后的密码规则，否则 v3 无法保存该配置
        password = self._value("init_password")
        try:
            ok = bool(password) and PasswordValidator(PasswordRuleConfig(**rule).to_rule()).validate(password).ok
        except ValidationError:
            ok = False

        if not ok:
            self.collector.warning(
                "init_password_invalid", "v2 固定初始密码不满足 v3 密码规则，改为随机生成", self.sample
            )
            return

        initial["generate_method"] = PasswordGenerateMethod.FIXED
        initial["fixed_password"] = password

    def _apply_password_expire(self, expire: Dict[str, Any]):
        if (valid_days := self._int_value("password_valid_days")) is not None:
            if valid_days == NEVER_EXPIRE_TIME:
                expire["valid_time"] = NEVER_EXPIRE_TIME
            elif valid_days > 0:
                expire["valid_time"] = min(valid_days, MAX_PASSWORD_VALID_TIME)

        intervals = self._value("password_expiration_notice_interval")
        if isinstance(intervals, list):
            expire["remind_before_expire"] = sorted({int(i) for i in intervals if str(i).isdigit() and int(i) > 0})

        if "password_expiration_notice_methods" in self.settings:
            methods = self._value("password_expiration_notice_methods") or []
            enabled = self.settings["password_expiration_notice_methods"].enabled
            expire["notification"]["enabled_methods"] = (
                [
                    _NOTICE_METHOD_TO_NOTIFICATION_METHOD[m]
                    for m in methods
                    if m in _NOTICE_METHOD_TO_NOTIFICATION_METHOD
                ]
                if enabled and isinstance(methods, list)
                else []
            )

    def _apply_login_limit(self, login_limit: Dict[str, Any]):
        if (max_retries := self._int_value("max_trail_times")) is not None:
            login_limit["max_retries"] = min(max(max_retries, 0), PASSWORD_MAX_RETRIES)

        if (lock_time := self._int_value("auto_unlock_seconds")) is not None:
            login_limit["lock_time"] = min(max(lock_time, NEVER_EXPIRE_TIME), MAX_LOCK_TIME)

        if (force_change := self._switch_value("force_reset_first_login")) is not None:
            login_limit["force_change_at_first_login"] = force_change
