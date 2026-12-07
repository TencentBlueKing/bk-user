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
import sqlite3
from contextlib import contextmanager

import pytest
from bkuser.upgrade.v2.readers import (
    V2DatasetReader,
    load_json,
    normalize_extras,
    normalize_options,
    to_aware_datetime,
)

# v2 相关表结构（仅包含迁移读取的字段）
_V2_SCHEMA = """
CREATE TABLE categories_profilecategory (
    id INTEGER, type TEXT, display_name TEXT, domain TEXT, `default` BOOL, enabled BOOL, status TEXT
);
CREATE TABLE profiles_profile (
    id INTEGER, category_id INTEGER, username TEXT, display_name TEXT, email TEXT, telephone TEXT,
    country_code TEXT, logo TEXT, code TEXT, position INTEGER, extras TEXT, status TEXT, enabled BOOL,
    wx_userid TEXT, wx_openid TEXT, language TEXT, time_zone TEXT, account_expiration_date DATE,
    password TEXT, password_update_time TIMESTAMP, password_valid_days INTEGER
);
CREATE TABLE departments_department (
    id INTEGER, category_id INTEGER, name TEXT, code TEXT, parent_id INTEGER, extras TEXT, enabled BOOL
);
CREATE TABLE departments_department_profiles (department_id INTEGER, profile_id INTEGER);
CREATE TABLE profiles_profile_leader (from_profile_id INTEGER, to_profile_id INTEGER);
CREATE TABLE profiles_dynamicfieldinfo (
    id INTEGER, name TEXT, display_name TEXT, type TEXT, `require` BOOL, `unique` BOOL, builtin BOOL,
    enabled BOOL, `default` TEXT, options TEXT
);
INSERT INTO categories_profilecategory VALUES (1, 'local', '默认目录', 'default.local', 1, 1, 'normal');
INSERT INTO profiles_profile VALUES (
    1, 1, 'zhangsan', ' 张三 ', NULL, '+8613800000001', NULL, NULL, NULL, NULL,
    '[{"key": "employee_id", "value": "E001"}]', 'NORMAL', 1, NULL, NULL, 'zh-cn', NULL,
    '2100-01-01', 'pbkdf2_sha256$1$x$y', '2024-01-01 08:00:00', 30
);
INSERT INTO departments_department VALUES (10, 1, '总公司', NULL, NULL, NULL, 1);
INSERT INTO departments_department_profiles VALUES (10, 1);
INSERT INTO profiles_profile_leader VALUES (1, 2);
INSERT INTO profiles_dynamicfieldinfo VALUES (1, 'hobby', '爱好', 'multi_enum', 0, 0, 0, 1, '[]', '[[0, "跑步"]]');
CREATE TABLE user_settings_settingmeta (id INTEGER, `key` TEXT);
CREATE TABLE user_settings_setting (id INTEGER, meta_id INTEGER, category_id INTEGER, value TEXT, enabled BOOL);
INSERT INTO user_settings_settingmeta VALUES (1, 'password_min_length'), (2, 'password_must_includes');
INSERT INTO user_settings_setting VALUES (1, 1, 1, '12', 1), (2, 2, 1, '["upper", "int"]', 0);
"""


class _SqliteCursor:
    """忽略 MySQL 专有的会话设置语句"""

    def __init__(self, cursor: sqlite3.Cursor):
        self._cursor = cursor

    def execute(self, sql: str):
        if not sql.startswith("SET SESSION"):
            self._cursor.execute(sql)

    @property
    def description(self):
        return self._cursor.description

    def fetchall(self):
        return self._cursor.fetchall()


class _SqliteConnection:
    """以 sqlite 模拟 v2 数据库连接"""

    def __init__(self):
        self.conn = sqlite3.connect(":memory:", detect_types=sqlite3.PARSE_DECLTYPES)
        self.conn.executescript(_V2_SCHEMA)

    @contextmanager
    def cursor(self):
        yield _SqliteCursor(self.conn.cursor())


def test_read_dataset(monkeypatch):
    monkeypatch.setattr("bkuser.upgrade.v2.readers.connections", {"bkuser_v2": _SqliteConnection()})

    dataset = V2DatasetReader("bkuser_v2").read()

    assert [c.domain for c in dataset.categories] == ["default.local"]
    profile = dataset.profiles[0]
    assert (profile.display_name, profile.email, profile.position) == ("张三", "", 0)
    assert profile.extras == {"employee_id": "E001"}
    assert profile.account_expiration_date == datetime.datetime(2100, 1, 1, tzinfo=datetime.timezone.utc)
    assert profile.password_update_time == datetime.datetime(2024, 1, 1, 8, tzinfo=datetime.timezone.utc)
    assert (dataset.departments[0].code, dataset.departments[0].extras) == ("", {})
    assert (dataset.department_profiles[0].department_id, dataset.leaders[0].leader_id) == (10, 2)
    assert dataset.dynamic_fields[0].options == [("0", "跑步")]
    assert dataset.dynamic_fields[0].default == []
    settings = dataset.settings_of(1)
    assert (settings["password_min_length"].value, settings["password_min_length"].enabled) == (12, True)
    assert (settings["password_must_includes"].value, settings["password_must_includes"].enabled) == (
        ["upper", "int"],
        False,
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, {}), ('{"a": 1}', {"a": 1}), (b'{"a": 1}', {"a": 1}), ("invalid", {}), ({"a": 1}, {"a": 1})],
)
def test_load_json(value, expected):
    assert load_json(value, {}) == expected


@pytest.mark.parametrize(
    ("extras", "expected"),
    [
        ({"a": 1}, {"a": 1}),
        ([{"key": "a", "value": 1}, {"invalid": True}], {"a": 1}),
        ("invalid", {}),
    ],
)
def test_normalize_extras(extras, expected):
    assert normalize_extras(extras) == expected


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        ([[0, "a"], ["1", "b"]], [("0", "a"), ("1", "b")]),
        ([{"id": 0, "value": "a"}], [("0", "a")]),
        ("invalid", []),
    ],
)
def test_normalize_options(options, expected):
    assert normalize_options(options) == expected


def test_to_aware_datetime():
    utc = datetime.timezone.utc
    assert to_aware_datetime(None) is None
    assert to_aware_datetime(datetime.date(2024, 1, 1)) == datetime.datetime(2024, 1, 1, tzinfo=utc)
    assert to_aware_datetime(datetime.datetime(2024, 1, 1, 8)) == datetime.datetime(2024, 1, 1, 8, tzinfo=utc)
