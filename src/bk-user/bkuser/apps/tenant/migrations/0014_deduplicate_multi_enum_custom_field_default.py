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

    waiting_update_fields = []
    for field in TenantUserCustomField.objects.filter(data_type="multi_enum"):
        if not isinstance(field.default, list) or not all(isinstance(v, str) for v in field.default):
            continue
        deduplicated = list(dict.fromkeys(field.default))
        if len(deduplicated) != len(field.default):
            field.default = deduplicated
            waiting_update_fields.append(field)

    if waiting_update_fields:
        TenantUserCustomField.objects.bulk_update(waiting_update_fields, fields=["default", "updated_at"])


class Migration(migrations.Migration):
    dependencies = [
        ("tenant", "0013_clear_unique_custom_field_default"),
    ]

    operations = [
        migrations.RunPython(forwards_func, reverse_code=migrations.RunPython.noop),
    ]
