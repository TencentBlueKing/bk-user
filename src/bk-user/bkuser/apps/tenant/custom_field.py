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

import math
from functools import cached_property
from typing import Any

from django.utils.translation import gettext_lazy as _

from bkuser.apps.tenant.constants import UserFieldDataType
from bkuser.apps.tenant.models import TenantUserCustomField


class CustomFieldValueError(ValueError):
    """自定义字段值解析异常"""


def _is_blank(value: Any) -> bool:
    """判断是否为 None、空字符串或纯空白字符串"""
    return value is None or (isinstance(value, str) and not value.strip())


def is_empty_value(value: Any) -> bool:
    """判断自定义字段值是否为空，包含多选枚举的空列表"""
    return _is_blank(value) or value == []


class CustomFieldValueParser:
    """租户用户自定义字段值解析器"""

    def __init__(self, field: TenantUserCustomField):
        self.field = field

    @cached_property
    def _option_ids(self) -> set[str]:
        return {opt["id"] for opt in self.field.options}

    @cached_property
    def _value_to_id(self) -> dict[str, str]:
        return {opt["value"]: opt["id"] for opt in self.field.options}

    def parse(self, value: Any) -> Any:
        """解析提交的用户值（枚举为 ID / 多选为 ID 列表）；空值归一化为空，不回填默认值"""
        value = self._convert(value)
        if self.field.required and is_empty_value(value):
            raise CustomFieldValueError(_("字段 {} 必须填值").format(self.field.display_name))
        return value

    def parse_text(self, value: str | None, separator: str = ",") -> Any:
        """解析外部文本值（枚举为展示值 / 多选为分隔文本）；空值时回填字段默认值"""
        parsed: Any = value
        if not _is_blank(value):
            if self.field.data_type == UserFieldDataType.ENUM:
                parsed = self._enum_label_to_id(value)
            elif self.field.data_type == UserFieldDataType.MULTI_ENUM:
                parsed = self._multi_enum_labels_to_ids(value, separator)

        parsed = self._convert(parsed)
        if is_empty_value(parsed):
            return self.parse(self.field.default)
        return parsed

    def validate_default(self, value: Any) -> Any:
        """校验并归一化字段配置的默认值；唯一字段禁止非空默认值"""
        value = self._convert(value)
        if self.field.unique and not is_empty_value(value):
            raise CustomFieldValueError(_("唯一性字段不支持设置默认值"))
        return value

    def _invalid_option(self, value: Any) -> CustomFieldValueError:
        options = list(self._value_to_id)
        return CustomFieldValueError(
            _("自定义字段 {} 值 {} 不在可选项 {} 中").format(self.field.display_name, value, options)
        )

    def _convert(self, value: Any) -> Any:
        match self.field.data_type:
            case UserFieldDataType.STRING:
                if _is_blank(value):
                    return ""
                if not isinstance(value, str):
                    raise CustomFieldValueError(
                        _("字段 {} 的值 {} 不是字符串类型").format(self.field.display_name, value)
                    )
                return value.strip()
            case UserFieldDataType.NUMBER:
                if _is_blank(value):
                    return ""
                return self._parse_number(value)
            case UserFieldDataType.ENUM:
                if _is_blank(value):
                    return ""
                if not isinstance(value, str) or value not in self._option_ids:
                    raise CustomFieldValueError(
                        _("字段 {} 的值 {} 不是可选项之一").format(self.field.display_name, value)
                    )
                return value
            case UserFieldDataType.MULTI_ENUM:
                return self._parse_multi_enum(value)
            case _:
                raise CustomFieldValueError(_("字段类型 {} 不被支持").format(self.field.data_type))

    def _enum_label_to_id(self, value: Any) -> str:
        if not isinstance(value, str) or value.strip() not in self._value_to_id:
            raise self._invalid_option(value)
        return self._value_to_id[value.strip()]

    def _multi_enum_labels_to_ids(self, value: Any, separator: str) -> list[str]:
        if not isinstance(value, str):
            raise self._invalid_option(value)
        labels = [s.strip() for s in value.split(separator) if s.strip()]
        if not labels:
            return []
        if any(label not in self._value_to_id for label in labels):
            raise self._invalid_option(labels)
        if len(set(labels)) != len(labels):
            raise CustomFieldValueError(_("字段 {} 的值 {} 中存在重复值").format(self.field.display_name, labels))
        return [self._value_to_id[label] for label in labels]

    def _parse_number(self, value: Any) -> int | float:
        # 整数直接解析，避免先转 float 丢失精度
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        if isinstance(value, (str, float)):
            try:
                if isinstance(value, str) and value.strip().lstrip("+-").isdigit():
                    return int(value)
                num = float(value)
            except ValueError:
                pass
            else:
                if math.isfinite(num):
                    return int(num) if num.is_integer() else num
        raise CustomFieldValueError(_("字段 {} 的值 {} 不是合法数字").format(self.field.display_name, value))

    def _parse_multi_enum(self, value: Any) -> list[str]:
        if is_empty_value(value):
            return []
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise CustomFieldValueError(_("多选枚举类型自定义字段值必须是字符串列表"))
        selected = set(value)
        if not selected.issubset(self._option_ids):
            raise CustomFieldValueError(_("字段 {} 的值 {} 不是可选项的子集").format(self.field.display_name, value))
        if len(selected) != len(value):
            raise CustomFieldValueError(_("字段 {} 的值 {} 中存在重复值").format(self.field.display_name, value))
        return list(value)
