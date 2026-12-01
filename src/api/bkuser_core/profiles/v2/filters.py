# -*- coding: utf-8 -*-
"""
TencentBlueKing is pleased to support the open source community by making 蓝鲸智云-用户管理(Bk-User) available.
Copyright (C) 2017-2021 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (the "License"); you may not use this file except in compliance with the License.
You may obtain a copy of the License at http://opensource.org/licenses/MIT
Unless required by applicable law or agreed to in writing, software distributed under the License is distributed on
an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the License for the
specific language governing permissions and limitations under the License.
"""
import logging
import re
from itertools import chain

from django.db.models import Q, QuerySet

from bkuser_core.apis.v2.viewset import AdvancedSearchFilter
from bkuser_core.categories.cache import get_default_category_domain_from_local_cache
from bkuser_core.profiles.validators import DOMAIN_REGEX, USERNAME_REGEX

logger = logging.getLogger(__name__)


class ProfileSearchFilter(AdvancedSearchFilter):
    """专供 profile 搜索使用"""

    @staticmethod
    def _make_exact_username_filter(exact_lookups, default_domain):
        """将规范账号按域归组；异常格式交回原 SQL，避免改变字符串比较语义。"""
        usernames_by_domain = {}
        for lookup_value in exact_lookups:
            username, separator, domain = lookup_value.partition("@")
            if not re.fullmatch(USERNAME_REGEX, username) or (separator and not re.fullmatch(DOMAIN_REGEX, domain)):
                return None
            domain = domain if separator else default_domain
            usernames_by_domain.setdefault((domain, bool(separator)), []).append(username)

        query = Q()
        for (domain, qualified), usernames in usernames_by_domain.items():
            domain_query = Q(domain=domain, username__in=usernames)
            if qualified:
                # 旧 SQL 对默认域只比较裸用户名；显式默认域后缀仍不应匹配。
                # 交由数据库比较域，保持其大小写及排序规则，不能在 Python 中判断相等。
                domain_query &= ~Q(domain=default_domain)
            query |= domain_query
        return query

    def make_lookups(self, query_data: dict, queryset: QuerySet, search_field: str) -> QuerySet:
        """针对 username 字段做特殊处理"""

        if not search_field == "username":
            return super().make_lookups(query_data, queryset, search_field)

        # FIXME: 逐步去除参数/弱化, 直到删除这里的逻辑

        exact_lookups, fuzzy_lookups = query_data.get("exact_lookups"), query_data.get("fuzzy_lookups")
        # default_domain = ProfileCategory.objects.get_default().domain
        default_domain = get_default_category_domain_from_local_cache()
        condition_str = 'if(`domain`=%s, `username`, CONCAT(`username`, "@", `domain`))'
        # 按时间范围筛选
        queryset = queryset.filter(self.make_time_filter(query_data))

        if exact_lookups:
            exact_filter = self._make_exact_username_filter(exact_lookups, default_domain)
            if exact_filter is not None:
                queryset = queryset.filter(exact_filter)
                # 两种查询参数同时存在时，仍保留旧代码的精确优先及最短匹配排序。
                if fuzzy_lookups:
                    queryset = self._try_best_match(
                        query_data.get("best_match"), queryset, condition_str, [default_domain]
                    )
                return queryset

            # 意图: 如果记录的domain == default.local则直接username=%s, 否则是 username@domain=%s
            lookup_sql = " OR ".join([f"({condition_str}=%s )"] * len(exact_lookups))
            lookups = exact_lookups
        elif fuzzy_lookups:
            lookup_sql = " OR ".join([f"{condition_str} LIKE %s"] * len(fuzzy_lookups))
            # https://docs.djangoproject.com/en/1.11/ref/models/querysets/#extra
            # 格外注意这里的参数拼接，任何用户输入都需要通过 Django 的方式放入语句
            lookups = [f"%{x}%" for x in fuzzy_lookups]
        else:
            return queryset

        # 最短匹配排在前面
        if fuzzy_lookups:
            queryset = self._try_best_match(query_data.get("best_match"), queryset, condition_str, [default_domain])

        # 相当于每一个查询都包含两个参数
        # if(`domain`=%s, `username`, CONCAT(`username`, "@", `domain`))=%s
        params = list(chain.from_iterable(zip([default_domain] * len(lookups), lookups)))
        return queryset.extra(where=[lookup_sql], params=params)
