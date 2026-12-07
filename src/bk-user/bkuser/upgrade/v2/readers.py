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
import datetime
import json
import logging
from typing import Any, Dict, List, Tuple

from django.db import connections

from bkuser.upgrade.v2.models import (
    V2Category,
    V2Dataset,
    V2Department,
    V2DepartmentProfile,
    V2DynamicField,
    V2Leader,
    V2Profile,
    V2Setting,
)

logger = logging.getLogger(__name__)

_CATEGORY_SQL = "SELECT id, type, display_name, domain, `default`, enabled, status FROM categories_profilecategory"

_PROFILE_SQL = (
    "SELECT id, category_id, username, display_name, email, telephone, country_code, logo, code, position, "
    "extras, status, enabled, wx_userid, wx_openid, language, time_zone, account_expiration_date, "
    "password, password_update_time, password_valid_days FROM profiles_profile"
)

_DEPARTMENT_SQL = "SELECT id, category_id, name, code, parent_id, extras, enabled FROM departments_department"

_DEPARTMENT_PROFILE_SQL = "SELECT department_id, profile_id FROM departments_department_profiles"

_LEADER_SQL = "SELECT from_profile_id AS profile_id, to_profile_id AS leader_id FROM profiles_profile_leader"

_DYNAMIC_FIELD_SQL = (
    "SELECT id, name, display_name, type, `require`, `unique`, builtin, enabled, `default`, options "
    "FROM profiles_dynamicfieldinfo"
)

_SETTING_SQL = (
    "SELECT s.category_id, m.`key`, s.value, s.enabled "
    "FROM user_settings_setting s JOIN user_settings_settingmeta m ON s.meta_id = m.id"
)


class V2DatasetReader:
    """从 v2 数据库读取全量源数据（只读）"""

    def __init__(self, using: str):
        self.using = using

    def read(self) -> V2Dataset:
        with connections[self.using].cursor() as cursor:
            # 防御：即使配置的不是只读账号，也确保本会话内不会写入 v2 数据库
            cursor.execute("SET SESSION TRANSACTION READ ONLY")

            return V2Dataset(
                categories=[V2Category(**self._normalize_category(r)) for r in self._fetch(cursor, _CATEGORY_SQL)],
                profiles=[V2Profile(**self._normalize_profile(r)) for r in self._fetch(cursor, _PROFILE_SQL)],
                departments=[
                    V2Department(**self._normalize_department(r)) for r in self._fetch(cursor, _DEPARTMENT_SQL)
                ],
                department_profiles=[V2DepartmentProfile(**r) for r in self._fetch(cursor, _DEPARTMENT_PROFILE_SQL)],
                leaders=[V2Leader(**r) for r in self._fetch(cursor, _LEADER_SQL)],
                dynamic_fields=[
                    V2DynamicField(**self._normalize_dynamic_field(r)) for r in self._fetch(cursor, _DYNAMIC_FIELD_SQL)
                ],
                settings=[
                    V2Setting(**r | {"value": load_json(r["value"], None)}) for r in self._fetch(cursor, _SETTING_SQL)
                ],
            )

    @staticmethod
    def _fetch(cursor, sql: str) -> List[Dict[str, Any]]:
        cursor.execute(sql)
        columns = [col[0] for col in cursor.description]
        return [dict(zip(columns, row, strict=True)) for row in cursor.fetchall()]

    @staticmethod
    def _normalize_category(row: Dict[str, Any]) -> Dict[str, Any]:
        return row | {"domain": row["domain"] or "", "display_name": row["display_name"] or ""}

    @staticmethod
    def _normalize_profile(row: Dict[str, Any]) -> Dict[str, Any]:
        str_fields = [
            "display_name",
            "email",
            "telephone",
            "country_code",
            "logo",
            "code",
            "wx_userid",
            "wx_openid",
            "language",
            "time_zone",
        ]
        return (
            row
            | {f: (row[f] or "").strip() for f in str_fields}
            | {
                "password": row["password"] or "",
                "position": row["position"] or 0,
                "extras": normalize_extras(load_json(row["extras"], {})),
                "account_expiration_date": to_aware_datetime(row["account_expiration_date"]),
                "password_update_time": to_aware_datetime(row["password_update_time"]),
            }
        )

    @staticmethod
    def _normalize_department(row: Dict[str, Any]) -> Dict[str, Any]:
        extras = load_json(row["extras"], {})
        return row | {
            "name": row["name"] or "",
            "code": (row["code"] or "").strip(),
            "extras": extras if isinstance(extras, dict) else {},
        }

    @staticmethod
    def _normalize_dynamic_field(row: Dict[str, Any]) -> Dict[str, Any]:
        return row | {
            "default": load_json(row["default"], row["default"]),
            "options": normalize_options(load_json(row["options"], [])),
        }


def load_json(value: Any, default: Any) -> Any:
    """v2 中 JSON 数据可能存储在 JSON 列或文本列中，统一解析"""
    if value is None:
        return default

    if isinstance(value, (bytes, str)):
        try:
            return json.loads(value)
        except ValueError:
            return default

    return value


def normalize_extras(extras: Any) -> Dict[str, Any]:
    """兼容 v2 extras 的两种存储格式：{key: value} 与 [{"key": key, "value": value}]"""
    if isinstance(extras, dict):
        return extras

    if isinstance(extras, list):
        return {item["key"]: item.get("value") for item in extras if isinstance(item, dict) and "key" in item}

    return {}


def normalize_options(options: Any) -> List[Tuple[str, str]]:
    """兼容 v2 自定义字段选项的两种格式：[[id, value]] 与 [{"id": id, "value": value}]"""
    if not isinstance(options, list):
        return []

    normalized = []
    for opt in options:
        if isinstance(opt, dict) and "id" in opt:
            normalized.append((str(opt["id"]), str(opt.get("value", opt["id"]))))
        elif isinstance(opt, (list, tuple)) and len(opt) == 2:  # noqa: PLR2004
            normalized.append((str(opt[0]), str(opt[1])))

    return normalized


def to_aware_datetime(value: datetime.date | datetime.datetime | None) -> datetime.datetime | None:
    """v2 数据库中的时间均以 UTC 存储，原生 SQL 读取到的是 naive datetime（日期字段则为 date）"""
    if value is None:
        return None

    if not isinstance(value, datetime.datetime):
        value = datetime.datetime.combine(value, datetime.time.min)

    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)

    return value
