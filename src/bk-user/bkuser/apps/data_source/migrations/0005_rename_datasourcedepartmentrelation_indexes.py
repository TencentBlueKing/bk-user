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
        ("data_source", "0004_datasource_name"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RenameIndex(
                    model_name="datasourcedepartmentrelation",
                    new_name="ds_dept_rel_tree_lft_rght_idx",
                    old_fields=("tree_id", "lft", "rght"),
                ),
                migrations.RenameIndex(
                    model_name="datasourcedepartmentrelation",
                    new_name="ds_dept_rel_parent_tree_idx",
                    old_fields=("parent_id", "tree_id", "lft"),
                ),
            ],
            state_operations=[
                migrations.AlterIndexTogether(
                    name="datasourcedepartmentrelation",
                    index_together=set(),
                ),
                migrations.AddIndex(
                    model_name="datasourcedepartmentrelation",
                    index=models.Index(
                        fields=["tree_id", "lft", "rght"],
                        name="ds_dept_rel_tree_lft_rght_idx",
                    ),
                ),
                migrations.AddIndex(
                    model_name="datasourcedepartmentrelation",
                    index=models.Index(
                        fields=["parent", "tree_id", "lft"],
                        name="ds_dept_rel_parent_tree_idx",
                    ),
                ),
            ],
        ),
        migrations.AddIndex(
            model_name="datasourcedepartmentrelation",
            index=models.Index(fields=["tree_id", "lft"], name="data_source_datasourcedepace5e"),
        ),
    ]
