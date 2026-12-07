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
from blue_krill.data_types.enum import EnumField, StrStructuredEnum
from django.utils.translation import gettext_lazy as _

from bkuser.apps.tenant.constants import TenantUserStatus, UserFieldDataType
from bkuser.plugins.constants import DataSourcePluginEnum

# 迁移操作人（记录在数据源等审计字段中）
MIGRATION_OPERATOR = "upgrade_from_v2"

# v2 内置字段：职位，v3 中作为枚举类型的自定义字段存在
V2_POSITION_FIELD_NAME = "position"

# v2 目录类型 -> v3 数据源插件 ID
CATEGORY_TYPE_TO_PLUGIN_ID = {
    "local": DataSourcePluginEnum.LOCAL,
    "ldap": DataSourcePluginEnum.LDAP,
    # v3 的 LDAP 插件通过 uuid_attribute 等配置兼容 Microsoft AD
    "mad": DataSourcePluginEnum.LDAP,
}

# v2 用户状态 -> v3 租户用户状态（DELETED 状态的用户不会被迁移）
PROFILE_STATUS_TO_TENANT_USER_STATUS = {
    "NORMAL": TenantUserStatus.ENABLED,
    "LOCKED": TenantUserStatus.DISABLED,
    "DISABLED": TenantUserStatus.DISABLED,
    "EXPIRED": TenantUserStatus.EXPIRED,
}

# v2 自定义字段类型 -> v3 自定义字段类型（timer 类型 v3 不支持）
DYNAMIC_FIELD_TYPE_TO_DATA_TYPE = {
    "string": UserFieldDataType.STRING,
    "number": UserFieldDataType.NUMBER,
    "one_enum": UserFieldDataType.ENUM,
    "multi_enum": UserFieldDataType.MULTI_ENUM,
}

# 预留自增 ID 时，在 v2 最大 ID 之上额外留出的空间，供并行期 v2 新增数据使用
DEFAULT_RESERVE_ID_GAP = 100000


class IssueLevel(StrStructuredEnum):
    """迁移问题级别"""

    # 阻塞迁移（除非显式 --force）
    ERROR = EnumField("error", label=_("错误"))
    # 有数据损失或后续风险，需要人工确认
    WARNING = EnumField("warning", label=_("警告"))
    # 仅提示
    INFO = EnumField("info", label=_("提示"))


class PasswordExpireFallback(StrStructuredEnum):
    """v2 用户缺少密码更新时间 / 有效天数时，密码过期时间的兜底策略"""

    IMMEDIATELY = EnumField("immediately", label=_("立即过期（登录后需修改密码）"))
    PERMANENT = EnumField("permanent", label=_("永不过期"))
