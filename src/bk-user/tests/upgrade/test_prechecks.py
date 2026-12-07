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
from typing import Dict

from bkuser.upgrade.v2.constants import IssueLevel
from bkuser.upgrade.v2.planner import MigrationPlanner, PlanOptions
from bkuser.upgrade.v2.plans import Issue

from tests.upgrade.conftest import DEFAULT_CATEGORY_ID, LDAP_CATEGORY_ID, _profile


def _issues(dataset, options, builtin_field_names) -> Dict[str, Issue]:
    return {i.code: i for i in MigrationPlanner(dataset, options, builtin_field_names).plan().issues}


def test_typical_dataset_has_no_error(v2_dataset, plan_options, builtin_field_names):
    issues = _issues(v2_dataset, plan_options, builtin_field_names)

    assert not [i for i in issues.values() if i.level == IssueLevel.ERROR]
    # lisi 没有密码，迁移后无法登录
    assert issues["password_missing"].samples == ["lisi"]


def test_raw_username_duplicated_across_categories(v2_dataset, plan_options, builtin_field_names):
    """不同目录间的同名用户通过用户名后缀区分，不再阻塞迁移"""
    v2_dataset.profiles.append(_profile(900113, LDAP_CATEGORY_ID, "ZhangSan", code="u-uuid-3"))
    issues = _issues(v2_dataset, plan_options, builtin_field_names)

    assert "username_duplicated_across_categories" not in issues
    issue = issues["raw_username_duplicated_across_categories"]
    assert issue.level == IssueLevel.INFO
    assert issue.samples == ["zhangsan (default.local,ldap.corp)"]


def test_username_duplicated_across_categories_with_suffix(v2_dataset, builtin_field_names):
    """加上指定的后缀后仍与其他目录的用户名冲突"""
    v2_dataset.profiles.append(_profile(900106, DEFAULT_CATEGORY_ID, "ldapuser1_x"))
    options = PlanOptions(username_suffixes={LDAP_CATEGORY_ID: "_x"})
    issues = _issues(v2_dataset, options, builtin_field_names)

    assert issues["username_suffix_invalid"].level == IssueLevel.ERROR
    assert issues["username_duplicated_across_categories"].samples == ["ldapuser1_x (default.local,ldap.corp)"]


def test_username_duplicated_in_category(v2_dataset, plan_options, builtin_field_names):
    v2_dataset.profiles.append(_profile(900106, DEFAULT_CATEGORY_ID, "ZHANGSAN"))
    issues = _issues(v2_dataset, plan_options, builtin_field_names)

    assert issues["username_duplicated_in_category"].level == IssueLevel.ERROR
    # 本地数据源 code 即 username，同样冲突
    assert issues["user_code_duplicated"].level == IssueLevel.ERROR


def test_invalid_username(v2_dataset, plan_options, builtin_field_names):
    v2_dataset.profiles.append(_profile(900106, DEFAULT_CATEGORY_ID, "bad name"))
    v2_dataset.profiles.append(_profile(900114, LDAP_CATEGORY_ID, "bad@name", code="u-uuid-4"))
    issues = _issues(v2_dataset, plan_options, builtin_field_names)

    # 本地数据源仅影响页面编辑，非本地数据源会导致同步失败
    assert issues["username_invalid_local"].level == IssueLevel.WARNING
    assert issues["username_invalid_sync"].level == IssueLevel.ERROR


def test_invalid_email(v2_dataset, plan_options, builtin_field_names):
    v2_dataset.profiles[1].email = "not-an-email"
    v2_dataset.profiles[-1].email = "bad"
    v2_dataset.profiles[2].email = ""
    issues = _issues(v2_dataset, plan_options, builtin_field_names)

    assert issues["email_invalid_local"].samples == ["zhangsan"]
    assert issues["email_invalid_sync"].samples == ["ldapuser2_ldap.corp"]
    assert issues["email_missing"].samples == ["lisi"]


def test_unsupported_password_algorithm(v2_dataset, plan_options, builtin_field_names):
    v2_dataset.profiles[1].password = "md5$salt$hash"
    issues = _issues(v2_dataset, plan_options, builtin_field_names)

    assert issues["password_algorithm_unsupported"].samples == ["zhangsan (md5)"]


def test_unique_custom_field_violated(v2_dataset, plan_options, builtin_field_names):
    v2_dataset.profiles[2].extras = {"employee_id": "E001"}
    issues = _issues(v2_dataset, plan_options, builtin_field_names)

    assert issues["custom_field_unique_violated"].samples == [f"{DEFAULT_CATEGORY_ID}:employee_id=E001"]
