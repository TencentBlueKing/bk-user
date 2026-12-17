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

from django.db import migrations


def forwards_func(apps, schema_editor):
    TenantUserCustomField = apps.get_model("tenant", "TenantUserCustomField")
    DataSourceUser = apps.get_model("data_source", "DataSourceUser")

    # 1. 唯一性自定义字段不允许设置默认值，将存量配置统一重置为 ""
    unique_number_fields = list(
        TenantUserCustomField.objects.filter(unique=True, data_type="number").values_list("tenant_id", "name")
    )
    TenantUserCustomField.objects.filter(unique=True).update(default="")

    # 2. 清理唯一数值字段中历史默认回填的 0，统一置空为 ""
    for tenant_id, field_name in unique_number_fields:
        users = list(
            DataSourceUser.objects.filter(
                data_source__owner_tenant_id=tenant_id,
                **{f"extras__{field_name}": 0},
            )
        )
        for u in users:
            u.extras[field_name] = ""
        if users:
            DataSourceUser.objects.bulk_update(users, fields=["extras"], batch_size=500)


class Migration(migrations.Migration):
    dependencies = [
        ("tenant", "0012_rename_virtualuser_relation_indexes"),
    ]

    operations = [
        migrations.RunPython(forwards_func, reverse_code=migrations.RunPython.noop),
    ]
