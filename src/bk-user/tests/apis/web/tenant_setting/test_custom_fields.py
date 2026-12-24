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

import pytest
from bkuser.apps.tenant.constants import UserFieldDataType
from bkuser.apps.tenant.models import TenantUserCustomField
from django.urls import reverse
from rest_framework import status

pytestmark = pytest.mark.django_db


class TestCustomField:
    def test_create_normal_custom_field(self, api_client):
        input_field = {
            "name": "test_num",
            "display_name": "数字测试",
            "data_type": UserFieldDataType.NUMBER,
            "required": False,
            "default": 0,
            "options": [],
        }
        resp = api_client.post(reverse("tenant_setting_custom_fields.create"), data=input_field)
        assert resp.status_code == status.HTTP_201_CREATED

    @pytest.mark.parametrize(
        ("name", "display_name", "required", "data_type", "options", "default"),
        [
            ("1_invalid_name", "111invalid_name", False, UserFieldDataType.STRING, [], ""),
            ("duplicate_builtin_field_display_name", "用户名", False, UserFieldDataType.STRING, [], ""),
            ("username", "用户名重复", False, UserFieldDataType.STRING, [], ""),
            ("enum_options_empty", "invalid_enum_options", False, UserFieldDataType.ENUM, [], ""),
            ("invalid_num", "非法数字", False, UserFieldDataType.NUMBER, [], True),
            ("invalid_num", "非法数字", False, UserFieldDataType.NUMBER, [], "inf"),
            (
                "duplicate_ids",
                "多选重复",
                False,
                UserFieldDataType.MULTI_ENUM,
                [{"id": "a", "value": "1"}],
                ["a", "a"],
            ),
            (
                "enum_multi_field_default_empty",
                "enum_multi_field_default_empty",
                False,
                UserFieldDataType.ENUM,
                [{"id": "a", "value": "1"}, {"id": "b", "value": "2"}],
                [],
            ),
            (
                "enum_options_id_duplicate",
                "enum_options_id_duplicate",
                False,
                UserFieldDataType.ENUM,
                [{"id": "a", "value": "1"}, {"id": "a", "value": "2"}],
                "",
            ),
            (
                "enum_options_value_duplicate",
                "enum_options_value_duplicate",
                False,
                UserFieldDataType.ENUM,
                [{"id": "a", "value": "1"}, {"id": "b", "value": "1"}],
                "",
            ),
            (
                "invalid_enum_options",
                "invalid_enum_options",
                False,
                UserFieldDataType.ENUM,
                [{"id": "", "value": ""}],
                "",
            ),
            (
                "invalid_enum_default",
                "invalid_enum_default",
                False,
                UserFieldDataType.ENUM,
                [{"id": "a", "value": "1"}],
                "b",
            ),
            (
                "invalid_enum_default",
                "invalid_enum_default",
                False,
                UserFieldDataType.ENUM,
                [{"id": "a", "value": "1"}],
                ["a"],
            ),
            (
                "invalid_multi_enum_default",
                "invalid_multi_enum_default",
                False,
                UserFieldDataType.MULTI_ENUM,
                [{"id": "a", "value": "1"}],
                "a",
            ),
            (
                "invalid_multi_enum_default",
                "invalid_multi_enum_default",
                False,
                UserFieldDataType.MULTI_ENUM,
                [{"id": "a", "value": "1"}],
                ["b"],
            ),
        ],
    )
    def test_create_custom_field_with_invalid_data(
        self, api_client, name, display_name, required, data_type, options, default
    ):
        input_field = {
            "name": name,
            "display_name": display_name,
            "required": required,
            "data_type": data_type,
            "options": options,
            "default": default,
        }
        resp = api_client.post(reverse("tenant_setting_custom_fields.create"), data=input_field)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    @pytest.mark.parametrize(
        ("data_type", "empty", "selected"),
        [(UserFieldDataType.ENUM, "", "b"), (UserFieldDataType.MULTI_ENUM, [], ["b"])],
    )
    def test_required_enum_without_default(self, api_client, data_type, empty, selected):
        data = {
            "name": "required_enum",
            "display_name": "必填枚举",
            "data_type": data_type,
            "required": True,
            "options": [{"id": "a", "value": "甲"}],
        }
        resp = api_client.post(reverse("tenant_setting_custom_fields.create"), data=data)
        assert resp.status_code == status.HTTP_201_CREATED
        field = TenantUserCustomField.objects.get(name=data["name"])
        assert field.default == empty

        url = reverse("tenant_setting_custom_fields.update_delete", kwargs={"id": field.id})
        update = {
            "display_name": data["display_name"],
            "options": [*data["options"], {"id": "b", "value": "乙"}],
            "mapping": {},
        }
        # 仅新增枚举选项、未删除旧选项时不允许传非空 mapping
        resp = api_client.put(url, data={**update, "default": empty, "mapping": {"": "b"}})
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

        for default in (selected, empty):
            resp = api_client.put(url, data={**update, "default": default})
            assert resp.status_code == status.HTTP_204_NO_CONTENT
            field.refresh_from_db()
            assert field.default == default

    def test_number_and_unique_custom_field_default(self, api_client):
        # 非唯一数值字段保留自定义默认值
        resp = api_client.post(
            reverse("tenant_setting_custom_fields.create"),
            data={
                "name": "num_with_val",
                "display_name": "有默认值数字",
                "data_type": UserFieldDataType.NUMBER,
                "required": False,
                "unique": False,
                "default": 18,
                "options": [],
            },
        )
        assert resp.status_code == status.HTTP_201_CREATED
        assert TenantUserCustomField.objects.get(name="num_with_val").default == 18

        # 唯一数值字段允许空默认值（归一化为 ""），不允许设置非空默认值（含 0）
        resp = api_client.post(
            reverse("tenant_setting_custom_fields.create"),
            data={
                "name": "unique_num_zero",
                "display_name": "唯一数字零",
                "data_type": UserFieldDataType.NUMBER,
                "required": False,
                "unique": True,
                "default": 0,
                "options": [],
            },
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "唯一性字段不支持设置默认值" in resp.data["message"]

        resp = api_client.post(
            reverse("tenant_setting_custom_fields.create"),
            data={
                "name": "unique_num_empty",
                "display_name": "唯一数字空",
                "data_type": UserFieldDataType.NUMBER,
                "required": False,
                "unique": True,
                "default": "",
                "options": [],
            },
        )
        assert resp.status_code == status.HTTP_201_CREATED
        field = TenantUserCustomField.objects.get(name="unique_num_empty")
        assert field.default == ""

        # 更新唯一字段同样禁止设置非空默认值
        resp = api_client.put(
            reverse("tenant_setting_custom_fields.update_delete", kwargs={"id": field.id}),
            data={"display_name": "唯一数字空", "default": 1, "options": []},
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "唯一性字段不支持设置默认值" in resp.data["message"]
