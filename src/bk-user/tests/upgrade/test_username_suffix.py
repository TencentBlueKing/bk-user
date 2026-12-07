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
from typing import Dict, List, Tuple

from bkuser.plugins.constants import DataSourcePluginEnum
from bkuser.upgrade.v2.plans import IssueCollector, PlannedDataSource
from bkuser.upgrade.v2.username_suffix import UsernameSuffixAllocator

DEFAULT_DS_ID, LDAP_DS_ID, HR_DS_ID = 1, 2, 3


def _allocate(
    raw_usernames: Dict[int, List[str]],
    locked: Dict[int, str] | None = None,
    specified: Dict[int, str] | None = None,
    domains: Tuple[str, str] = ("ldap.corp", "hr.corp"),
) -> Tuple[Dict[int, str], Dict[str, List[str]]]:
    data_sources = [
        PlannedDataSource(
            id=DEFAULT_DS_ID,
            name="默认目录",
            plugin_id=DataSourcePluginEnum.LOCAL,
            v2_type="local",
            domain="default.local",
            is_default=True,
        ),
        PlannedDataSource(
            id=LDAP_DS_ID,
            name="LDAP",
            plugin_id=DataSourcePluginEnum.LDAP,
            v2_type="ldap",
            domain=domains[0],
            is_default=False,
        ),
        PlannedDataSource(
            id=HR_DS_ID,
            name="HR",
            plugin_id=DataSourcePluginEnum.LOCAL,
            v2_type="local",
            domain=domains[1],
            is_default=False,
        ),
    ]
    collector = IssueCollector()
    UsernameSuffixAllocator(data_sources, raw_usernames, locked or {}, specified or {}, collector).allocate()
    return {ds.id: ds.username_suffix for ds in data_sources}, {i.code: i.samples for i in collector.issues}


def test_suggest_by_domain():
    suffixes, issues = _allocate({DEFAULT_DS_ID: ["zhangsan"], LDAP_DS_ID: ["zhangsan"], HR_DS_ID: ["lisi"]})

    assert suffixes == {DEFAULT_DS_ID: "", LDAP_DS_ID: "_ldap.corp", HR_DS_ID: "_hr.corp"}
    assert issues == {"username_suffix_assigned": ["2:ldap.corp -> _ldap.corp", "3:hr.corp -> _hr.corp"]}


def test_shorten_when_too_long():
    # 25 + len("_ldap.corp") = 35 > 32，退而使用登录域第一段
    suffixes, _ = _allocate({LDAP_DS_ID: ["a" * 25]})
    assert suffixes[LDAP_DS_ID] == "_ldap"

    # 28 + len("_ldap") = 33 > 32，继续截断
    suffixes, _ = _allocate({LDAP_DS_ID: ["a" * 28]})
    assert suffixes[LDAP_DS_ID] == "_lda"


def test_shorten_when_conflict():
    # 默认目录中已有 zhangsan_ldap.corp，加上 _ldap.corp 后会冲突
    suffixes, _ = _allocate({DEFAULT_DS_ID: ["zhangsan_ldap.corp"], LDAP_DS_ID: ["zhangsan"]})
    assert suffixes[LDAP_DS_ID] == "_ldap"


def test_avoid_duplicated_suffix():
    # 两个目录的登录域第一段相同，且长度都只允许使用第一段
    suffixes, _ = _allocate(
        {LDAP_DS_ID: ["a" * 25], HR_DS_ID: ["b" * 25]},
        domains=("corp.example", "corp.internal"),
    )
    assert (suffixes[LDAP_DS_ID], suffixes[HR_DS_ID]) == ("_corp", "_cor")


def test_specified_suffix():
    suffixes, issues = _allocate({LDAP_DS_ID: ["zhangsan"]}, specified={LDAP_DS_ID: "-ad"})

    assert suffixes[LDAP_DS_ID] == "-ad"
    assert "username_suffix_invalid" not in issues


def test_specified_suffix_invalid():
    suffixes, issues = _allocate({LDAP_DS_ID: ["zhangsan"]}, specified={LDAP_DS_ID: "_bad_"})

    assert suffixes[LDAP_DS_ID] == "_bad_"
    assert issues["username_suffix_invalid"] == ["2:ldap.corp -> _bad_"]


def test_locked_suffix():
    """v3 中已创建的数据源，后缀不可修改（包括未配置后缀的情况）"""
    suffixes, issues = _allocate(
        {LDAP_DS_ID: ["zhangsan"]}, locked={LDAP_DS_ID: "_old"}, specified={LDAP_DS_ID: "_new"}
    )
    assert suffixes[LDAP_DS_ID] == "_old"
    assert issues == {"username_suffix_assigned": ["3:hr.corp -> _hr.corp"]}

    suffixes, issues = _allocate({DEFAULT_DS_ID: ["zhangsan"], LDAP_DS_ID: ["zhangsan"]}, locked={LDAP_DS_ID: ""})
    assert suffixes[LDAP_DS_ID] == ""
    assert issues["username_suffix_locked_invalid"] == ["2:ldap.corp -> "]


def test_unavailable():
    # 用户名已达 32 位，任何后缀都会超长
    suffixes, issues = _allocate({LDAP_DS_ID: ["a" * 32]})

    assert suffixes[LDAP_DS_ID] == ""
    assert issues["username_suffix_unavailable"] == ["2:ldap.corp"]
