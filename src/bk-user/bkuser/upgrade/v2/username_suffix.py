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
"""非默认目录的用户名后缀分配

v2 不同目录间允许同名用户，而 v3 要求同租户内实名数据源的用户名唯一，因此非默认目录迁移后，
数据源用户名为 `原始用户名 + 后缀`，bk_username 仍为 `原始用户名@登录域`。
后缀只能在创建数据源时设置，因此所有非默认目录都会加后缀，避免切换后再出现同名时无法处理。
"""

import re
from typing import Dict, List, Set

from bkuser.apps.data_source.constants import DATA_SOURCE_USERNAME_REGEX
from bkuser.upgrade.v2.plans import IssueCollector, PlannedDataSource

# 后缀只能包含用户名允许的字符，且需以字母或数字结尾（用户名不能以符号结尾）
_SUFFIX_REGEX = re.compile(r"^[a-zA-Z0-9._-]*[a-zA-Z0-9]$")

# 截断登录域时，最长保留的字符数
_MAX_TRUNCATED_LABEL_LENGTH = 6


class UsernameSuffixAllocator:
    """为非默认目录分配用户名后缀

    优先级：v3 中已存在的配置（创建后不可修改） > 用户指定 > 自动建议（`_` + 登录域，过长时逐步缩短）
    """

    def __init__(
        self,
        data_sources: List[PlannedDataSource],
        raw_usernames: Dict[int, List[str]],
        locked_suffixes: Dict[int, str],
        specified_suffixes: Dict[int, str],
        collector: IssueCollector,
    ):
        """
        :param raw_usernames: {数据源 ID: 原始用户名列表}
        :param locked_suffixes: {数据源 ID: 后缀}，v3 中已创建的数据源的后缀（未配置后缀则为空字符串）
        :param specified_suffixes: {数据源 ID: 后缀}，用户指定的后缀
        """
        self.data_sources = data_sources
        self.raw_usernames = {
            ds_id: [u for u in usernames if re.fullmatch(DATA_SOURCE_USERNAME_REGEX, u)]
            for ds_id, usernames in raw_usernames.items()
        }
        self.locked_suffixes = locked_suffixes
        self.specified_suffixes = specified_suffixes
        self.collector = collector

    def allocate(self) -> None:
        """为非默认数据源设置 username_suffix"""
        used_suffixes: Set[str] = set()
        used_usernames: Set[str] = {
            u.lower() for ds in self.data_sources if ds.is_default for u in self.raw_usernames.get(ds.id, [])
        }

        for ds in sorted(self.data_sources, key=lambda d: d.id):
            if ds.is_default:
                continue

            suffix = self._choose_suffix(ds, used_suffixes, used_usernames)
            ds.username_suffix = suffix
            used_suffixes.add(suffix.lower())
            used_usernames |= {(u + suffix).lower() for u in self.raw_usernames.get(ds.id, [])}

    def _choose_suffix(self, ds: PlannedDataSource, used_suffixes: Set[str], used_usernames: Set[str]) -> str:
        sample = f"{ds.id}:{ds.domain}"
        usernames = self.raw_usernames.get(ds.id, [])

        if ds.id in self.locked_suffixes:
            suffix = self.locked_suffixes[ds.id]
            if problem := self._check(suffix, usernames, used_suffixes, used_usernames, check_format=False):
                self.collector.error(
                    "username_suffix_locked_invalid",
                    f"数据源已在 v3 中创建，其用户名后缀不可修改，但当前不可用：{problem}",
                    f"{sample} -> {suffix}",
                )
            return suffix

        if ds.id in self.specified_suffixes:
            suffix = self.specified_suffixes[ds.id]
            if problem := self._check(suffix, usernames, used_suffixes, used_usernames):
                self.collector.error(
                    "username_suffix_invalid", f"指定的用户名后缀不可用：{problem}", f"{sample} -> {suffix}"
                )
            else:
                self.collector.info("username_suffix_assigned", "非默认目录的用户名后缀", f"{sample} -> {suffix}")
            return suffix

        for suffix in self._gen_candidates(ds.domain):
            if self._check(suffix, usernames, used_suffixes, used_usernames) is None:
                self.collector.info("username_suffix_assigned", "非默认目录的用户名后缀", f"{sample} -> {suffix}")
                return suffix

        self.collector.error(
            "username_suffix_unavailable",
            "无法根据登录域生成可用的用户名后缀，请通过 --username-suffix 指定",
            sample,
        )
        return ""

    @staticmethod
    def _gen_candidates(domain: str) -> List[str]:
        """候选后缀：完整登录域 -> 登录域第一段 -> 第一段逐步截断"""
        label = domain.split(".")[0]
        candidates = [f"_{domain}", f"_{label}"] + [
            f"_{label[:length]}" for length in range(min(len(label), _MAX_TRUNCATED_LABEL_LENGTH), 0, -1)
        ]
        return list(dict.fromkeys(candidates))

    @staticmethod
    def _check(
        suffix: str, usernames: List[str], used_suffixes: Set[str], used_usernames: Set[str], check_format: bool = True
    ) -> str | None:
        """检查后缀是否可用，不可用时返回原因"""
        if check_format and not _SUFFIX_REGEX.fullmatch(suffix):
            return "后缀只能包含字母、数字及 ._-，且需以字母或数字结尾"

        if suffix and suffix.lower() in used_suffixes:
            return "与其他目录的后缀重复"

        if invalid := [u for u in usernames if not re.fullmatch(DATA_SOURCE_USERNAME_REGEX, u + suffix)]:
            return f"{len(invalid)} 个用户名加上后缀后不符合用户名规则（如长度超过 32 位），例如 {invalid[0]}"

        if conflicts := [u for u in usernames if (u + suffix).lower() in used_usernames]:
            return f"{len(conflicts)} 个用户名加上后缀后与其他目录的用户名冲突，例如 {conflicts[0]}"

        return None
