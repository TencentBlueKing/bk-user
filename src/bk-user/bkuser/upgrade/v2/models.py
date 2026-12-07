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
"""v2 版本用户管理的源数据（只读），字段与 v2 数据库表一一对应"""

import datetime
from typing import Any, Dict, List, Tuple

from pydantic import BaseModel


class V2Category(BaseModel):
    """用户目录（categories_profilecategory）"""

    id: int
    type: str
    display_name: str
    domain: str
    default: bool
    enabled: bool
    status: str

    @property
    def is_active(self) -> bool:
        return self.enabled and self.status == "normal"


class V2Profile(BaseModel):
    """用户（profiles_profile）"""

    id: int
    category_id: int
    username: str
    display_name: str = ""
    email: str = ""
    telephone: str = ""
    country_code: str = ""
    logo: str = ""
    code: str = ""
    position: int = 0
    extras: Dict[str, Any] = {}
    status: str
    enabled: bool
    wx_userid: str = ""
    wx_openid: str = ""
    language: str = ""
    time_zone: str = ""
    account_expiration_date: datetime.datetime | None = None
    password: str = ""
    password_update_time: datetime.datetime | None = None
    password_valid_days: int | None = None

    @property
    def is_active(self) -> bool:
        return self.enabled and self.status != "DELETED"


class V2Department(BaseModel):
    """部门（departments_department）"""

    id: int
    category_id: int
    name: str
    code: str = ""
    parent_id: int | None = None
    extras: Dict[str, Any] = {}
    enabled: bool


class V2DepartmentProfile(BaseModel):
    """部门 - 用户关系（departments_department_profiles）"""

    department_id: int
    profile_id: int


class V2Leader(BaseModel):
    """用户 - 上级关系（profiles_profile_leader）"""

    profile_id: int
    leader_id: int


class V2DynamicField(BaseModel):
    """用户自定义字段（profiles_dynamicfieldinfo）"""

    id: int
    name: str
    display_name: str
    type: str
    require: bool
    unique: bool
    builtin: bool
    enabled: bool
    default: Any = None
    # [(选项 ID, 选项值)]
    options: List[Tuple[str, str]] = []


class V2Setting(BaseModel):
    """目录设置（user_settings_setting 关联 user_settings_settingmeta）"""

    category_id: int
    key: str
    value: Any = None
    enabled: bool


class V2Dataset(BaseModel):
    """v2 全量源数据"""

    categories: List[V2Category] = []
    profiles: List[V2Profile] = []
    departments: List[V2Department] = []
    department_profiles: List[V2DepartmentProfile] = []
    leaders: List[V2Leader] = []
    dynamic_fields: List[V2DynamicField] = []
    settings: List[V2Setting] = []

    def settings_of(self, category_id: int) -> Dict[str, V2Setting]:
        return {s.key: s for s in self.settings if s.category_id == category_id}

    @property
    def max_category_id(self) -> int:
        return max((c.id for c in self.categories), default=0)

    @property
    def max_profile_id(self) -> int:
        return max((p.id for p in self.profiles), default=0)

    @property
    def max_department_id(self) -> int:
        return max((d.id for d in self.departments), default=0)
