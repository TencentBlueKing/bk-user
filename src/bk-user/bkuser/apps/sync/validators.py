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

# ignore custom logger must use %s string format in this file
# ruff: noqa: G004
from collections import defaultdict

from bkuser.apps.data_source.models import DataSource, DataSourceUser
from bkuser.apps.sync.loggers import TaskLogger
from bkuser.apps.tenant.custom_field import is_empty_value
from bkuser.apps.tenant.models import TenantUserCustomField


class DataSourceUserExtrasUniqueValidator:
    """数据源用户额外字段唯一性校验"""

    def __init__(self, data_source: DataSource, logger: TaskLogger):
        self.data_source = data_source
        self.logger = logger
        self.has_duplicate_unique_value = False

    def validate(self) -> None:
        unique_custom_fields = TenantUserCustomField.objects.filter(
            tenant_id=self.data_source.owner_tenant_id, unique=True
        )
        if not unique_custom_fields.exists():
            self.logger.info(f"no unique custom fields found in tenant {self.data_source.owner_tenant_id}, skip...")
            return

        user_extras_map = dict(
            DataSourceUser.objects.filter(data_source=self.data_source).values_list("username", "extras")
        )
        for f in unique_custom_fields:
            self.logger.info(f"checking unique custom field {f.display_name}({f.name})...")
            counter = defaultdict(list)
            for username, extras in user_extras_map.items():
                value = extras.get(f.name)
                if not is_empty_value(value):
                    counter[value].append(username)

            for val, usernames in counter.items():
                if len(usernames) == 1:
                    continue

                self.has_duplicate_unique_value = True
                self.logger.error(
                    f"custom field {f.display_name}({f.name}) has duplicate unique value {val}, usernames: {usernames}"
                )

        if self.has_duplicate_unique_value:
            raise ValueError("duplicate unique values found")
