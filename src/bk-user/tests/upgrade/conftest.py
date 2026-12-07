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

import pytest
from bkuser.upgrade.v2.models import (
    V2Category,
    V2Dataset,
    V2Department,
    V2DepartmentProfile,
    V2DynamicField,
    V2Leader,
    V2Profile,
    V2Setting,
)
from bkuser.upgrade.v2.planner import PlanOptions
from django.contrib.auth.hashers import make_password

# 使用较大的 ID，避免与测试中 v3 内置数据的自增 ID 冲突
DEFAULT_CATEGORY_ID = 900001
LDAP_CATEGORY_ID = 900002

ZHANGSAN_PASSWORD = "Passw0rd!2024"

# v2 默认目录配置的固定初始密码（满足映射后的 v3 密码规则）
INIT_PASSWORD = "Bk@Admin#2024xyz"


def _profile(id: int, category_id: int, username: str, **kwargs) -> V2Profile:
    return V2Profile(
        id=id,
        category_id=category_id,
        username=username,
        display_name=kwargs.pop("display_name", username.upper()),
        email=kwargs.pop("email", f"{username}@example.com"),
        status=kwargs.pop("status", "NORMAL"),
        enabled=kwargs.pop("enabled", True),
        **kwargs,
    )


def build_v2_dataset() -> V2Dataset:
    """典型的 v2 数据：默认本地目录（含 admin） + LDAP 目录"""
    password_update_time = datetime.datetime(2024, 1, 1, tzinfo=datetime.timezone.utc)
    return V2Dataset(
        categories=[
            V2Category(
                id=DEFAULT_CATEGORY_ID,
                type="local",
                display_name="默认目录",
                domain="default.local",
                default=True,
                enabled=True,
                status="normal",
            ),
            V2Category(
                id=LDAP_CATEGORY_ID,
                type="ldap",
                display_name="LDAP 目录",
                domain="ldap.corp",
                default=False,
                enabled=True,
                status="normal",
            ),
            V2Category(
                id=900003,
                type="local",
                display_name="已停用目录",
                domain="inactive",
                default=False,
                enabled=False,
                status="inactive",
            ),
        ],
        departments=[
            V2Department(id=900201, category_id=DEFAULT_CATEGORY_ID, name="总公司", enabled=True),
            V2Department(id=900202, category_id=DEFAULT_CATEGORY_ID, name="研发部", parent_id=900201, enabled=True),
            V2Department(id=900203, category_id=DEFAULT_CATEGORY_ID, name="产品部", parent_id=900201, enabled=True),
            V2Department(id=900205, category_id=DEFAULT_CATEGORY_ID, name="已删除", enabled=False),
            V2Department(id=900211, category_id=LDAP_CATEGORY_ID, name="LDAP-Root", code="d-uuid-1", enabled=True),
            V2Department(
                id=900212,
                category_id=LDAP_CATEGORY_ID,
                name="LDAP-Sub",
                code="d-uuid-2",
                parent_id=900211,
                enabled=True,
            ),
        ],
        profiles=[
            _profile(900101, DEFAULT_CATEGORY_ID, "admin", password=make_password("admin")),
            _profile(
                900102,
                DEFAULT_CATEGORY_ID,
                "zhangsan",
                display_name="张三",
                telephone="+8613800000001",
                position=1,
                extras={"employee_id": "E001", "hobby": [0, 1], "unknown_key": "x"},
                password=make_password(ZHANGSAN_PASSWORD),
                password_update_time=password_update_time,
                password_valid_days=30,
                language="en",
                time_zone="Asia/Tokyo",
                wx_userid="wx-zhangsan",
            ),
            _profile(900103, DEFAULT_CATEGORY_ID, "lisi", status="LOCKED", password_valid_days=-1),
            _profile(900104, DEFAULT_CATEGORY_ID, "wangwu", status="DELETED", enabled=False),
            _profile(900111, LDAP_CATEGORY_ID, "ldapuser1", code="u-uuid-1"),
            _profile(900112, LDAP_CATEGORY_ID, "ldapuser2", code="u-uuid-2"),
        ],
        department_profiles=[
            V2DepartmentProfile(department_id=900202, profile_id=900102),
            V2DepartmentProfile(department_id=900201, profile_id=900103),
            V2DepartmentProfile(department_id=900211, profile_id=900111),
            V2DepartmentProfile(department_id=900212, profile_id=900112),
        ],
        leaders=[
            V2Leader(profile_id=900102, leader_id=900103),
            V2Leader(profile_id=900112, leader_id=900111),
            # 跨目录的上级关系，v3 中不支持
            V2Leader(profile_id=900111, leader_id=900102),
        ],
        dynamic_fields=[
            V2DynamicField(
                id=1,
                name="position",
                display_name="",
                type="one_enum",
                require=False,
                unique=False,
                builtin=True,
                enabled=True,
                default=0,
                options=[("0", "普通职员"), ("1", "组长")],
            ),
            V2DynamicField(
                id=2,
                name="employee_id",
                display_name="工号",
                type="string",
                require=False,
                unique=True,
                builtin=False,
                enabled=True,
                default="",
            ),
            V2DynamicField(
                id=3,
                name="hobby",
                display_name="爱好",
                type="multi_enum",
                require=False,
                unique=False,
                builtin=False,
                enabled=True,
                default=[],
                options=[("0", "跑步"), ("1", "游泳")],
            ),
            V2DynamicField(
                id=4,
                name="birthday",
                display_name="生日",
                type="timer",
                require=False,
                unique=False,
                builtin=False,
                enabled=True,
            ),
        ],
        settings=[
            V2Setting(category_id=DEFAULT_CATEGORY_ID, key=key, value=value, enabled=enabled)
            for key, value, enabled in V2_PASSWORD_SETTINGS
        ],
    )


# v2 默认目录的密码设置
V2_PASSWORD_SETTINGS = [
    ("password_min_length", 8, True),
    ("password_must_includes", ["upper", "lower", "int"], True),
    ("exclude_elements_config", {"keyboard_seq": 4, "num_seq": 5, "special_seq": 3}, True),
    ("password_valid_days", 180, True),
    ("password_expiration_notice_interval", [7, 1], True),
    ("password_expiration_notice_methods", ["send_email", "send_sms"], True),
    ("init_password_method", "fixed_preset", True),
    ("init_password", INIT_PASSWORD, True),
    ("max_password_history", 2, True),
    ("max_trail_times", 5, True),
    ("auto_unlock_seconds", 1800, True),
    ("force_reset_first_login", True, False),
]


@pytest.fixture
def v2_dataset() -> V2Dataset:
    return build_v2_dataset()


@pytest.fixture
def plan_options() -> PlanOptions:
    return PlanOptions()


@pytest.fixture
def builtin_field_names() -> set:
    return {"username", "full_name", "email", "phone"}
