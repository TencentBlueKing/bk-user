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
"""v2 -> v3 迁移计划：已按 v3 语义完成映射、可直接写入的数据"""

import datetime
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

from bkuser.apps.tenant.constants import TenantUserIdRuleEnum
from bkuser.plugins.constants import DataSourcePluginEnum
from bkuser.upgrade.v2.constants import IssueLevel


@dataclass
class Issue:
    """同一类问题聚合后的结果"""

    level: IssueLevel
    code: str
    message: str
    count: int = 0
    samples: List[str] = field(default_factory=list)


class IssueCollector:
    """按 (level, code, message) 聚合问题，只保留有限的样例"""

    max_samples = 20

    def __init__(self):
        self._issues: Dict[Tuple[str, str, str], Issue] = {}

    def add(self, level: IssueLevel, code: str, message: str, sample: str | None = None):
        key = (level.value, code, message)
        issue = self._issues.setdefault(key, Issue(level=level, code=code, message=message))
        issue.count += 1
        if sample is not None and len(issue.samples) < self.max_samples:
            issue.samples.append(sample)

    def error(self, code: str, message: str, sample: str | None = None):
        self.add(IssueLevel.ERROR, code, message, sample)

    def warning(self, code: str, message: str, sample: str | None = None):
        self.add(IssueLevel.WARNING, code, message, sample)

    def info(self, code: str, message: str, sample: str | None = None):
        self.add(IssueLevel.INFO, code, message, sample)

    @property
    def issues(self) -> List[Issue]:
        order = {IssueLevel.ERROR: 0, IssueLevel.WARNING: 1, IssueLevel.INFO: 2}
        return sorted(self._issues.values(), key=lambda i: (order[i.level], i.code))


@dataclass
class PlannedDataSource:
    # 与 v2 目录 ID 保持一致（兼容 API 中的 category_id）
    id: int
    name: str
    plugin_id: str
    v2_type: str
    domain: str
    is_default: bool
    # 本地数据源插件配置（由 v2 目录的密码设置映射而来），非本地数据源为空
    local_plugin_config: Dict[str, Any] = field(default_factory=dict)
    # 用户名后缀（数据源用户名 = 原始用户名 + 后缀），默认目录不加后缀
    username_suffix: str = ""

    @property
    def is_local(self) -> bool:
        return self.plugin_id == DataSourcePluginEnum.LOCAL

    @property
    def tenant_user_id_rule(self) -> TenantUserIdRuleEnum:
        return TenantUserIdRuleEnum.USERNAME if self.is_default else TenantUserIdRuleEnum.RAW_USERNAME_WITH_DOMAIN


@dataclass
class PlannedCustomField:
    name: str
    display_name: str
    data_type: str
    required: bool
    unique: bool
    default: Any
    options: List[Dict[str, str]]
    use_digit_option_id: bool


@dataclass
class PlannedDepartment:
    # 与 v2 部门 ID 保持一致，同时作为数据源部门 ID 与租户部门 ID
    id: int
    data_source_id: int
    code: str
    name: str
    parent_code: str | None
    extras: Dict[str, Any]


@dataclass
class PlannedUser:
    # 与 v2 用户 ID 保持一致（兼容 API 中的 profile id）
    id: int
    data_source_id: int
    code: str
    # 数据源用户名（存储用户名）= 原始用户名 + 数据源的用户名后缀
    username: str
    # v2 中的用户名
    raw_username: str
    full_name: str
    email: str
    phone: str
    phone_country_code: str
    logo: str
    extras: Dict[str, Any]
    # 蓝鲸用户唯一标识（bk_username），与 v2 username / username@domain 保持一致
    tenant_user_id: str
    status: str
    language: str
    time_zone: str
    wx_userid: str
    wx_openid: str
    account_expired_at: datetime.datetime
    password: str
    password_updated_at: datetime.datetime | None
    password_expired_at: datetime.datetime | None
    department_codes: List[str] = field(default_factory=list)
    leader_codes: List[str] = field(default_factory=list)


@dataclass
class MigrationPlan:
    tenant_id: str
    data_sources: List[PlannedDataSource] = field(default_factory=list)
    custom_fields: List[PlannedCustomField] = field(default_factory=list)
    departments: List[PlannedDepartment] = field(default_factory=list)
    users: List[PlannedUser] = field(default_factory=list)
    issues: List[Issue] = field(default_factory=list)

    # v2 中各类数据的最大 ID（含未迁移的数据），用于预留 v3 自增 ID
    max_v2_category_id: int = 0
    max_v2_profile_id: int = 0
    max_v2_department_id: int = 0

    def departments_of(self, data_source_id: int) -> List[PlannedDepartment]:
        return self._departments_by_data_source.get(data_source_id, [])

    def users_of(self, data_source_id: int) -> List[PlannedUser]:
        return self._users_by_data_source.get(data_source_id, [])

    @property
    def has_error(self) -> bool:
        return any(i.level == IssueLevel.ERROR for i in self.issues)

    @property
    def _departments_by_data_source(self) -> Dict[int, List[PlannedDepartment]]:
        grouped = defaultdict(list)
        for d in self.departments:
            grouped[d.data_source_id].append(d)
        return grouped

    @property
    def _users_by_data_source(self) -> Dict[int, List[PlannedUser]]:
        grouped = defaultdict(list)
        for u in self.users:
            grouped[u.data_source_id].append(u)
        return grouped
