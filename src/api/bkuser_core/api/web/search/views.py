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
from collections.abc import Iterable
from typing import Dict, List

from django.db.models import Case, IntegerField, Q, Value, When
from django.utils.translation import gettext_lazy as _
from rest_framework import generics
from rest_framework.response import Response

from .serializers import (
    SearchInputSLZ,
    SearchResultDepartmentOutputSLZ,
    SearchResultOutputSLZ,
    SearchResultProfileOutputSLZ,
)
from bkuser_core.api.web.utils import get_operator
from bkuser_core.bkiam.exceptions import IAMPermissionDenied
from bkuser_core.bkiam.permissions import IAMAction, Permission
from bkuser_core.departments.models import Department
from bkuser_core.profiles.models import DynamicFieldInfo, Profile

# from collections import defaultdict


logger = logging.getLogger(__name__)


class SearchApi(generics.ListAPIView):
    serializer_class = SearchResultOutputSLZ

    def get_profile_field_name(self, field) -> str:
        return {
            "email": _("邮箱"),
            "qq": _("QQ"),
            "display_name": _("全名"),
            "telephone": _("手机号"),
            "extras": _("自定义字段"),
            "username": _("用户名"),
        }.get(field, field)

    def _search_profiles(self, operator: str, keyword: str, max_items: int) -> List[Dict]:
        results = []
        try:
            dept_ft_for_profile = Permission().make_filter_of_department(operator, IAMAction.MANAGE_DEPARTMENT)
            logger.info("global search `%s`, make a filter for profile: %s", keyword, dept_ft_for_profile)
        except IAMPermissionDenied as e:
            logger.warning("user %s has no permission to search profiles in department", operator)
            raise e
        else:
            standard_filter = (
                Q(username__icontains=keyword)
                | Q(display_name__icontains=keyword)
                | Q(email__icontains=keyword)
                | Q(telephone__icontains=keyword)
                | Q(qq__icontains=keyword)
            )
            profile_qs = Profile.objects.all()
            if dept_ft_for_profile:
                profile_qs = profile_qs.filter(dept_ft_for_profile)

            # NOTE: 先兼容目前前端需要的空数据结构
            profile_result: Dict[str, List] = {
                "username": [],
                "display_name": [],
                "email": [],
                "telephone": [],
                "qq": [],
                "extras": [],
            }

            # 用与候选查询一致的数据库匹配规则确认命中，避免 Python 大小写判断再次丢弃结果。
            # 精确用户名最高优先，其余标准字段沿用原来的归类顺序。
            priorities = [
                ("username", Q(username__iexact=keyword)),
                ("email", Q(email__icontains=keyword)),
                ("username", Q(username__icontains=keyword)),
                ("display_name", Q(display_name__icontains=keyword)),
                ("telephone", Q(telephone__icontains=keyword)),
                ("qq", Q(qq__icontains=keyword)),
            ]
            profiles = list(
                profile_qs.filter(standard_filter)
                .annotate(
                    search_priority=Case(
                        *[When(condition, then=Value(index)) for index, (_, condition) in enumerate(priorities)],
                        output_field=IntegerField(),
                    )
                )
                .order_by("search_priority", "id")
                .distinct()[:max_items]
            )
            for profile in profiles:
                field = priorities[profile.search_priority][0]
                profile_result[field].append(profile)

            remaining = max_items - len(profiles)
            if remaining:
                extra_fields = DynamicFieldInfo.objects.filter(enabled=True, builtin=False).values(
                    "name", "display_name"
                )
                extra_field_display_name_map = {f["name"]: f["display_name"] for f in extra_fields}
                matched_extras = {}
                if extra_field_display_name_map:
                    # extras 文本查询只负责缩小候选范围。逐批确认有效字段命中后才计数，
                    # 不让已删除字段、JSON 键名等误命中占用结果名额。
                    candidates = (
                        profile_qs.filter(extras__icontains=keyword)
                        .exclude(pk__in=[profile.pk for profile in profiles])
                        .order_by("id")
                        .values("id", "extras")
                        .distinct()
                    )
                    for candidate in candidates.iterator(chunk_size=200):
                        for key, value in candidate["extras"].items():
                            display_name = extra_field_display_name_map.get(key)
                            if not display_name or not value or not isinstance(value, Iterable):
                                continue
                            # 字符串保持模糊搜索；枚举列表等容器继续使用原来的成员匹配。
                            matched = (
                                keyword.casefold() in value.casefold() if isinstance(value, str) else keyword in value
                            )
                            if matched:
                                matched_extras[candidate["id"]] = display_name
                                break
                        if len(matched_extras) >= remaining:
                            break

                # 只读取最终选中用户的完整数据，再次保留相同权限范围，并去掉部门关联产生的重复。
                for profile in profile_qs.filter(pk__in=matched_extras).order_by("id").distinct():
                    profile.hit_extra_display_name = matched_extras[profile.pk]
                    profile_result["extras"].append(profile)

            for key, items in profile_result.items():
                results.append(
                    {
                        "type": key,
                        "display_name": self.get_profile_field_name(key),
                        "items": SearchResultProfileOutputSLZ(items, many=True).data,
                    }
                )

        return results

    def _search_departments(self, operator: str, keyword: str, max_items: int) -> List[Dict]:
        results = []
        try:
            dept_ft = Permission().make_department_filter(operator, IAMAction.MANAGE_DEPARTMENT)
            logger.info("global search `%s`, make a filter for department: %s", keyword, dept_ft)
        except IAMPermissionDenied as e:
            logger.warning("user %s has no permission to search department", operator)
            raise e
        else:
            department_qs = Department.objects.filter(
                name__icontains=keyword,
            )
            if dept_ft:
                department_qs = department_qs.filter(dept_ft)

            departments = department_qs.all()[:max_items]
            if departments:
                results.append(
                    {
                        "type": "department",
                        "display_name": _("组织"),
                        "items": SearchResultDepartmentOutputSLZ(departments, many=True).data,
                    }
                )

        return results

    def get(self, request, *args, **kwargs):
        operator = get_operator(self.request)

        slz = SearchInputSLZ(data=self.request.query_params)
        slz.is_valid(raise_exception=True)
        data = slz.validated_data

        # max_items 为统一参数；兼容旧页面使用的 page_size，显式 max_items 优先。
        max_items = min(data.get("max_items", data.get("page_size", 20)), 100)
        keyword = data["keyword"]
        if not keyword:
            return Response(data=[])

        result = []

        # NOTE: include disabled!
        result.extend(self._search_profiles(operator, keyword, max_items))
        result.extend(self._search_departments(operator, keyword, max_items))

        return Response(SearchResultOutputSLZ(result, many=True).data)
