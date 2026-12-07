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
"""迁移计划的预检查：以 v3 的约束（同步 / 导入 / 登录）校验映射后的数据"""

import re
from collections import Counter, defaultdict
from typing import Dict, List, Set

from django.contrib.auth.hashers import get_hashers

from bkuser.apps.data_source.constants import DATA_SOURCE_USERNAME_REGEX
from bkuser.apps.sync.constants import EMAIL_REGEX
from bkuser.upgrade.v2.plans import IssueCollector, MigrationPlan, PlannedDataSource, PlannedUser


def run_prechecks(plan: MigrationPlan, collector: IssueCollector) -> None:
    data_source_map = {ds.id: ds for ds in plan.data_sources}

    _check_usernames(plan.users, data_source_map, collector)
    _check_cross_data_source_usernames(plan.users, data_source_map, collector)
    _check_tenant_user_ids(plan.users, collector)
    _check_emails(plan.users, data_source_map, collector)
    _check_passwords(plan.users, data_source_map, collector)
    _check_unique_custom_fields(plan, collector)


def _check_usernames(
    users: List[PlannedUser], data_source_map: Dict[int, PlannedDataSource], collector: IssueCollector
):
    """v3 用户名规则：非本地数据源同步时不合法会导致整个同步任务失败，本地数据源则无法在页面上编辑保存"""
    usernames_by_ds: Dict[int, Counter[str]] = defaultdict(Counter)
    for u in users:
        usernames_by_ds[u.data_source_id][u.username.lower()] += 1

        if re.fullmatch(DATA_SOURCE_USERNAME_REGEX, u.username):
            continue

        if data_source_map[u.data_source_id].is_local:
            collector.warning(
                "username_invalid_local",
                f"用户名不符合 v3 规则 {DATA_SOURCE_USERNAME_REGEX.pattern}，迁移后无法在页面上编辑保存",
                u.username,
            )
        else:
            collector.error(
                "username_invalid_sync",
                f"用户名不符合 v3 规则 {DATA_SOURCE_USERNAME_REGEX.pattern}，切换后该数据源的同步任务将失败",
                u.username,
            )

    for ds_id, counter in usernames_by_ds.items():
        for username, cnt in counter.items():
            if cnt > 1:
                collector.error(
                    "username_duplicated_in_category", "同一目录下存在仅大小写不同的用户名", f"{ds_id}:{username}"
                )


def _check_cross_data_source_usernames(
    users: List[PlannedUser], data_source_map: Dict[int, PlannedDataSource], collector: IssueCollector
):
    """v3 要求同一租户下所有实名数据源的用户名（忽略大小写）唯一，否则冲突的用户会在同步时被排除并删除"""
    ds_ids_by_username: Dict[str, Set[int]] = defaultdict(set)
    ds_ids_by_raw_username: Dict[str, Set[int]] = defaultdict(set)
    for u in users:
        ds_ids_by_username[u.username.lower()].add(u.data_source_id)
        ds_ids_by_raw_username[u.raw_username.lower()].add(u.data_source_id)

    def _domains(ds_ids: Set[int]) -> str:
        return ",".join(data_source_map[i].domain or str(i) for i in sorted(ds_ids))

    for username, ds_ids in ds_ids_by_username.items():
        if len(ds_ids) > 1:
            collector.error(
                "username_duplicated_across_categories",
                "加上用户名后缀后，多个目录中仍存在相同的用户名（忽略大小写），需调整 --username-suffix",
                f"{username} ({_domains(ds_ids)})",
            )

    for raw_username, ds_ids in ds_ids_by_raw_username.items():
        if len(ds_ids) > 1:
            collector.info(
                "raw_username_duplicated_across_categories",
                "多个目录中存在同名用户，迁移后通过用户名后缀区分（bk_username 不变）",
                f"{raw_username} ({_domains(ds_ids)})",
            )


def _check_tenant_user_ids(users: List[PlannedUser], collector: IssueCollector):
    counter = Counter(u.tenant_user_id for u in users)
    for tenant_user_id, cnt in counter.items():
        if cnt > 1:
            collector.error("tenant_user_id_duplicated", "生成的 bk_username 重复", tenant_user_id)


def _check_emails(users: List[PlannedUser], data_source_map: Dict[int, PlannedDataSource], collector: IssueCollector):
    for u in users:
        if not u.email:
            collector.info("email_missing", "邮箱为空（v3 中邮箱为必填字段，编辑用户时需要补充）", u.username)
            continue

        if re.fullmatch(EMAIL_REGEX, u.email):
            continue

        if data_source_map[u.data_source_id].is_local:
            collector.warning("email_invalid_local", "邮箱格式不合法，迁移后无法在页面上编辑保存", u.username)
        else:
            collector.error("email_invalid_sync", "邮箱格式不合法，切换后该数据源的同步任务将失败", u.username)


def _check_passwords(
    users: List[PlannedUser], data_source_map: Dict[int, PlannedDataSource], collector: IssueCollector
):
    algorithms = {h.algorithm for h in get_hashers()}
    for u in users:
        if not data_source_map[u.data_source_id].is_local:
            continue

        if not u.password:
            collector.warning("password_missing", "本地用户没有密码，迁移后无法登录（需管理员重置密码）", u.username)
            continue

        algorithm = u.password.split("$", 1)[0]
        if algorithm not in algorithms:
            collector.error(
                "password_algorithm_unsupported",
                f"密码哈希算法不在 v3 支持范围 {sorted(algorithms)} 内，迁移后无法登录",
                f"{u.username} ({algorithm})",
            )


def _check_unique_custom_fields(plan: MigrationPlan, collector: IssueCollector):
    """唯一性自定义字段在同一数据源内存在重复值时，v3 同步时的唯一性校验会失败"""
    for f in plan.custom_fields:
        if not f.unique:
            continue

        counter = Counter(
            (u.data_source_id, str(u.extras.get(f.name))) for u in plan.users if u.extras.get(f.name) not in [None, ""]
        )
        for (ds_id, value), cnt in counter.items():
            if cnt > 1:
                collector.warning(
                    "custom_field_unique_violated", "唯一性自定义字段存在重复值", f"{ds_id}:{f.name}={value}"
                )
