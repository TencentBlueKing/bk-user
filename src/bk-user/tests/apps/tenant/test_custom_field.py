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

from importlib import import_module

import pytest
from bkuser.apps.tenant import custom_field
from bkuser.apps.tenant.constants import UserFieldDataType
from bkuser.apps.tenant.models import TenantUserCustomField
from django.apps import apps


@pytest.mark.parametrize(
    ("data_type", "default", "empty"),
    [
        (UserFieldDataType.STRING, "北京", ""),
        (UserFieldDataType.NUMBER, 0, ""),
        (UserFieldDataType.ENUM, "a", ""),
        (UserFieldDataType.MULTI_ENUM, ["a"], []),
    ],
)
def test_clear_import_and_default_are_distinct(data_type, default, empty):
    field = TenantUserCustomField(data_type=data_type, default=default, options=[{"id": "a", "value": "甲"}])
    parser = custom_field.CustomFieldValueParser(field)
    for value in (None, "", "  ", empty):
        assert parser.parse(value) == empty
    for text in (None, "", "  "):
        assert parser.parse_text(text) == default

    field.required = True
    assert parser.validate_default(empty) == empty
    assert parser.parse_text(None) == default
    with pytest.raises(custom_field.CustomFieldValueError, match="必须填值"):
        parser.parse(empty)
    field.default = empty
    with pytest.raises(custom_field.CustomFieldValueError, match="必须填值"):
        parser.parse_text("  ")


@pytest.mark.parametrize(
    ("data_type", "invalid"),
    [
        (UserFieldDataType.STRING, []),
        (UserFieldDataType.NUMBER, []),
        (UserFieldDataType.NUMBER, True),
        (UserFieldDataType.NUMBER, float("-inf")),
        (UserFieldDataType.NUMBER, float("nan")),
        (UserFieldDataType.ENUM, []),
        (UserFieldDataType.ENUM, "甲"),
        (UserFieldDataType.MULTI_ENUM, "a"),
        (UserFieldDataType.MULTI_ENUM, ["a", "a"]),
        (UserFieldDataType.MULTI_ENUM, [{}]),
    ],
)
def test_reject_invalid_values_and_defaults(data_type, invalid):
    field = TenantUserCustomField(data_type=data_type, options=[{"id": "a", "value": "甲"}])
    parser = custom_field.CustomFieldValueParser(field)
    for parse in (parser.parse, parser.validate_default):
        with pytest.raises(custom_field.CustomFieldValueError):
            parse(invalid)


def test_number_preserves_integers():
    parser = custom_field.CustomFieldValueParser(TenantUserCustomField(data_type=UserFieldDataType.NUMBER))
    for number in (0, 2**53 + 1):
        assert parser.parse_text(str(number)) == number
        assert parser.parse(number) == number
        assert parser.parse(str(number)) == number
    assert isinstance(parser.parse("12.0"), int)
    assert parser.parse(" 1.25 ") == 1.25


@pytest.mark.parametrize("separator", [",", "/"])
def test_multi_enum_from_text(separator):
    field = TenantUserCustomField(
        data_type=UserFieldDataType.MULTI_ENUM,
        default=["a"],
        options=[{"id": "a", "value": "甲"}, {"id": "b", "value": "乙"}],
    )
    parser = custom_field.CustomFieldValueParser(field)
    assert parser.parse_text(f"乙{separator} 甲", separator) == ["b", "a"]
    fallback = parser.parse_text(f"{separator} {separator}", separator)
    assert fallback == ["a"]
    assert fallback is not field.default
    with pytest.raises(custom_field.CustomFieldValueError, match=r"\['甲', '甲'\].*重复"):
        parser.parse_text(f"甲{separator}甲", separator)


@pytest.mark.parametrize("value", [None, "", "   ", []])
def test_is_empty_value_true(value):
    assert custom_field.is_empty_value(value) is True


@pytest.mark.parametrize("value", [0, 0.0, "0", "abc", ["a"]])
def test_is_empty_value_false(value):
    assert custom_field.is_empty_value(value) is False


@pytest.mark.django_db
def test_deduplicate_multi_enum_default_migration(random_tenant):
    migration = import_module("bkuser.apps.tenant.migrations.0014_deduplicate_multi_enum_custom_field_default")
    field = TenantUserCustomField.objects.create(
        tenant=random_tenant,
        name="legacy_hobbies",
        display_name="历史爱好",
        data_type=UserFieldDataType.MULTI_ENUM,
        default=["a", "a", "b", "a"],
        options=[{"id": "a", "value": "甲"}, {"id": "b", "value": "乙"}],
    )

    migration.forwards_func(apps, None)
    field.refresh_from_db()
    assert field.default == ["a", "b"]
    assert custom_field.CustomFieldValueParser(field).parse_text(None) == ["a", "b"]
