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

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("tenant", "0011_set_email_field_required"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RenameIndex(
                    model_name="virtualuserapprelation",
                    new_name="tenant_vu_app_user_idx",
                    old_fields=("app_code", "tenant_user"),
                ),
                migrations.RenameIndex(
                    model_name="virtualuserownerrelation",
                    new_name="tenant_vu_owner_user_idx",
                    old_fields=("owner", "tenant_user"),
                ),
            ],
            state_operations=[
                migrations.AlterIndexTogether(
                    name="virtualuserapprelation",
                    index_together=set(),
                ),
                migrations.AlterIndexTogether(
                    name="virtualuserownerrelation",
                    index_together=set(),
                ),
                migrations.AddIndex(
                    model_name="virtualuserapprelation",
                    index=models.Index(
                        fields=["app_code", "tenant_user"],
                        name="tenant_vu_app_user_idx",
                    ),
                ),
                migrations.AddIndex(
                    model_name="virtualuserownerrelation",
                    index=models.Index(
                        fields=["owner", "tenant_user"],
                        name="tenant_vu_owner_user_idx",
                    ),
                ),
            ],
        ),
    ]
