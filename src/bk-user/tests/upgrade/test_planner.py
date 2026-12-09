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
import datetime
from typing import Dict

import pytest
from bkuser.apps.tenant.constants import TenantUserIdRuleEnum, TenantUserStatus
from bkuser.common.constants import PERMANENT_TIME
from bkuser.plugins.constants import DataSourcePluginEnum
from bkuser.plugins.local.utils import gen_dept_code
from bkuser.upgrade.v2.constants import IssueLevel, PasswordExpireFallback
from bkuser.upgrade.v2.models import V2Category, V2Department
from bkuser.upgrade.v2.planner import PASSWORD_EXPIRED_IMMEDIATELY_AT, MigrationPlanner, PlanOptions
from bkuser.upgrade.v2.plans import Issue, MigrationPlan, PlannedUser

from tests.upgrade.conftest import DEFAULT_CATEGORY_ID, LDAP_CATEGORY_ID


def _plan(dataset, options, builtin_field_names) -> MigrationPlan:
    return MigrationPlanner(dataset, options, builtin_field_names).plan()


def _users(plan: MigrationPlan) -> Dict[str, PlannedUser]:
    return {u.raw_username: u for u in plan.users}


def _issues(plan: MigrationPlan) -> Dict[str, Issue]:
    return {i.code: i for i in plan.issues}


class TestDataSourcePlan:
    def test_categories_to_data_sources(self, v2_dataset, plan_options, builtin_field_names):
        plan = _plan(v2_dataset, plan_options, builtin_field_names)

        data_sources = {ds.id: ds for ds in plan.data_sources}
        # 未启用的目录不迁移，目录 ID 即数据源 ID
        assert set(data_sources) == {DEFAULT_CATEGORY_ID, LDAP_CATEGORY_ID}
        assert data_sources[DEFAULT_CATEGORY_ID].plugin_id == DataSourcePluginEnum.LOCAL
        assert data_sources[DEFAULT_CATEGORY_ID].tenant_user_id_rule == TenantUserIdRuleEnum.USERNAME
        assert data_sources[LDAP_CATEGORY_ID].plugin_id == DataSourcePluginEnum.LDAP
        assert data_sources[LDAP_CATEGORY_ID].tenant_user_id_rule == TenantUserIdRuleEnum.RAW_USERNAME_WITH_DOMAIN
        # 非默认目录的用户名后缀默认为 `_` + 登录域，默认目录不加后缀
        assert (data_sources[DEFAULT_CATEGORY_ID].username_suffix, data_sources[LDAP_CATEGORY_ID].username_suffix) == (
            "",
            "_ldap.corp",
        )

        issues = _issues(plan)
        assert issues["category_inactive"].level == IssueLevel.INFO
        assert issues["data_source_need_reconfigure"].samples == [f"{LDAP_CATEGORY_ID}:LDAP 目录"]

    def test_unsupported_category_type(self, v2_dataset, plan_options, builtin_field_names):
        v2_dataset.categories.append(
            V2Category(
                id=900009, type="tof", display_name="TOF", domain="tof", default=False, enabled=True, status="normal"
            )
        )
        plan = _plan(v2_dataset, plan_options, builtin_field_names)

        assert 900009 not in {ds.id for ds in plan.data_sources}
        assert _issues(plan)["category_plugin_unsupported"].level == IssueLevel.ERROR
        assert plan.has_error

    def test_exclude_category(self, v2_dataset, builtin_field_names):
        options = PlanOptions(exclude_category_ids={LDAP_CATEGORY_ID})
        plan = _plan(v2_dataset, options, builtin_field_names)

        assert {ds.id for ds in plan.data_sources} == {DEFAULT_CATEGORY_ID}
        assert all(u.data_source_id == DEFAULT_CATEGORY_ID for u in plan.users)

    def test_default_category_cannot_be_excluded(self, v2_dataset, builtin_field_names):
        options = PlanOptions(exclude_category_ids={DEFAULT_CATEGORY_ID})
        plan = _plan(v2_dataset, options, builtin_field_names)

        assert _issues(plan)["default_category_invalid"].level == IssueLevel.ERROR


class TestUserPlan:
    def test_ids_and_usernames(self, v2_dataset, plan_options, builtin_field_names):
        users = _users(_plan(v2_dataset, plan_options, builtin_field_names))

        # admin 与其他用户一样平移，已删除的用户不迁移
        assert set(users) == {"admin", "zhangsan", "lisi", "ldapuser1", "ldapuser2"}
        assert (users["admin"].id, users["admin"].tenant_user_id) == (900101, "admin")
        # 用户 ID 保持不变，bk_username 与 v2 一致
        assert users["zhangsan"].id == 900102
        assert users["zhangsan"].tenant_user_id == "zhangsan"
        assert users["ldapuser1"].tenant_user_id == "ldapuser1@ldap.corp"
        # 数据源用户名 = 原始用户名 + 后缀，bk_username 仍为 原始用户名@登录域
        assert (users["zhangsan"].username, users["ldapuser1"].username) == ("zhangsan", "ldapuser1_ldap.corp")

    def test_codes_follow_plugin_rules(self, v2_dataset, plan_options, builtin_field_names):
        users = _users(_plan(v2_dataset, plan_options, builtin_field_names))

        # 本地数据源的 code 即 username，与 Excel 导入规则一致
        assert users["zhangsan"].code == "zhangsan"
        # 非本地数据源沿用 v2 code
        assert users["ldapuser1"].code == "u-uuid-1"

    def test_attributes(self, v2_dataset, plan_options, builtin_field_names):
        users = _users(_plan(v2_dataset, plan_options, builtin_field_names))

        zhangsan = users["zhangsan"]
        assert (zhangsan.phone, zhangsan.phone_country_code) == ("13800000001", "86")
        assert (zhangsan.language, zhangsan.time_zone, zhangsan.wx_userid) == ("en", "Asia/Tokyo", "wx-zhangsan")
        assert zhangsan.status == TenantUserStatus.ENABLED
        assert zhangsan.account_expired_at == PERMANENT_TIME
        assert users["lisi"].status == TenantUserStatus.DISABLED

    def test_extras(self, v2_dataset, plan_options, builtin_field_names):
        plan = _plan(v2_dataset, plan_options, builtin_field_names)
        users = _users(plan)

        # 枚举值使用选项 ID（字符串），多选枚举为 ID 列表，未提供的使用默认值
        assert users["zhangsan"].extras == {"position": "1", "employee_id": "E001", "hobby": ["0", "1"]}
        assert users["lisi"].extras == {"position": "0", "employee_id": "", "hobby": []}

        issues = _issues(plan)
        assert issues["custom_field_type_unsupported"].samples == ["birthday (timer)"]
        assert issues["user_extras_dropped"].samples == ["unknown_key"]

    def test_password_expired_at(self, v2_dataset, plan_options, builtin_field_names):
        users = _users(_plan(v2_dataset, plan_options, builtin_field_names))

        assert users["zhangsan"].password_expired_at == datetime.datetime(2024, 1, 31, tzinfo=datetime.timezone.utc)
        assert users["lisi"].password_expired_at == PERMANENT_TIME
        # 非本地数据源没有账密信息
        assert users["ldapuser1"].password == ""
        assert users["ldapuser1"].password_expired_at is None

    @pytest.mark.parametrize(
        ("fallback", "expected"),
        [
            (PasswordExpireFallback.IMMEDIATELY, PASSWORD_EXPIRED_IMMEDIATELY_AT),
            (PasswordExpireFallback.PERMANENT, PERMANENT_TIME),
        ],
    )
    def test_password_expire_fallback(self, v2_dataset, builtin_field_names, fallback, expected):
        v2_dataset.profiles[1].password_valid_days = None
        options = PlanOptions(password_expire_fallback=fallback)
        users = _users(_plan(v2_dataset, options, builtin_field_names))

        assert users["zhangsan"].password_expired_at == expected

    def test_relations(self, v2_dataset, plan_options, builtin_field_names):
        plan = _plan(v2_dataset, plan_options, builtin_field_names)
        users = _users(plan)

        assert users["zhangsan"].department_codes == [gen_dept_code("总公司/研发部")]
        assert users["zhangsan"].leader_codes == ["lisi"]
        assert users["ldapuser2"].department_codes == ["d-uuid-2"]
        assert users["ldapuser2"].leader_codes == ["u-uuid-1"]
        # 跨目录的上级关系被丢弃
        assert users["ldapuser1"].leader_codes == []
        assert _issues(plan)["leader_relation_dropped"].samples == ["ldapuser1_ldap.corp"]


class TestDepartmentPlan:
    def test_ids_and_codes(self, v2_dataset, plan_options, builtin_field_names):
        plan = _plan(v2_dataset, plan_options, builtin_field_names)
        depts = {d.id: d for d in plan.departments}

        assert set(depts) == {900201, 900202, 900203, 900211, 900212}
        # 本地数据源部门 code 为组织路径的 sha256，与 Excel 导入规则一致
        assert depts[900202].code == gen_dept_code("总公司/研发部")
        assert depts[900202].parent_code == gen_dept_code("总公司")
        assert depts[900212].code == "d-uuid-2"
        assert depts[900212].parent_code == "d-uuid-1"

    def test_duplicated_sibling_names(self, v2_dataset, plan_options, builtin_field_names):
        v2_dataset.departments.append(
            V2Department(id=900206, category_id=DEFAULT_CATEGORY_ID, name="研发部", parent_id=900201, enabled=True)
        )
        plan = _plan(v2_dataset, plan_options, builtin_field_names)
        depts = {d.id: d for d in plan.departments}

        assert depts[900202].code == gen_dept_code("总公司/研发部")
        assert depts[900206].code == gen_dept_code("总公司/研发部#v2-900206")
        assert _issues(plan)["department_code_duplicated"].level == IssueLevel.ERROR

    def test_missing_parent_becomes_root(self, v2_dataset, plan_options, builtin_field_names):
        v2_dataset.departments.append(
            V2Department(id=900207, category_id=DEFAULT_CATEGORY_ID, name="孤儿", parent_id=900205, enabled=True)
        )
        plan = _plan(v2_dataset, plan_options, builtin_field_names)
        dept = next(d for d in plan.departments if d.id == 900207)

        assert (dept.code, dept.parent_code) == (gen_dept_code("孤儿"), None)
        assert _issues(plan)["department_parent_missing"].samples == ["900207"]

    def test_ldap_department_without_code(self, v2_dataset, plan_options, builtin_field_names):
        v2_dataset.departments[-1].code = ""
        plan = _plan(v2_dataset, plan_options, builtin_field_names)

        assert next(d for d in plan.departments if d.id == 900212).code == "v2-dept-900212"
        assert _issues(plan)["department_code_missing"].level == IssueLevel.ERROR


class TestCustomFieldPlan:
    def _employee_id(self, plan: MigrationPlan):
        return next(f for f in plan.custom_fields if f.name == "employee_id")

    def test_unique_downgraded_by_empty_values(self, v2_dataset, plan_options, builtin_field_names):
        """多个用户没有填写唯一性字段（迁移为空字符串），v3 的唯一性校验同样会失败"""
        plan = _plan(v2_dataset, plan_options, builtin_field_names)

        assert self._employee_id(plan).unique is False
        assert _issues(plan)["custom_field_unique_downgraded"].level == IssueLevel.WARNING

    def test_unique_kept(self, v2_dataset, plan_options, builtin_field_names):
        for idx, p in enumerate(v2_dataset.profiles):
            p.extras["employee_id"] = f"E{idx:03d}"
        plan = _plan(v2_dataset, plan_options, builtin_field_names)

        assert self._employee_id(plan).unique is True
        assert "custom_field_unique_downgraded" not in _issues(plan)

    def test_unique_downgraded_by_duplicated_values(self, v2_dataset, plan_options, builtin_field_names):
        for idx, p in enumerate(v2_dataset.profiles):
            p.extras["employee_id"] = f"E{idx:03d}"
        # 默认目录中 lisi 与 zhangsan 的工号重复
        v2_dataset.profiles[2].extras["employee_id"] = v2_dataset.profiles[1].extras["employee_id"]
        plan = _plan(v2_dataset, plan_options, builtin_field_names)

        assert self._employee_id(plan).unique is False
        assert _issues(plan)["custom_field_unique_downgraded"].samples == [
            f"employee_id（1 个重复值，如 {DEFAULT_CATEGORY_ID}:employee_id='E001'）"
        ]
