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
import logging
from typing import Dict, List

from django.db.models import QuerySet
from drf_yasg.utils import swagger_auto_schema
from rest_framework import generics, status
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from bkuser.apis.open_v3.mixins import OpenApiCommonMixin
from bkuser.apis.open_v3.pagination import gen_pagination_class
from bkuser.apis.open_v3.serializers.user import (
    TenantUserContactProfileListInputSLZ,
    TenantUserContactProfileListOutputSLZ,
    TenantUserDepartmentListInputSLZ,
    TenantUserDepartmentListOutputSLZ,
    TenantUserDisplayInfoListInputSLZ,
    TenantUserDisplayInfoListOutputSLZ,
    TenantUserLeaderListOutputSLZ,
    TenantUserListOutputSLZ,
    TenantUserLookupInputSLZ,
    TenantUserLookupOutputSLZ,
    TenantUserRetrieveOutputSLZ,
    TenantUserSensitiveInfoListInputSLZ,
    TenantUserSensitiveInfoListOutputSLZ,
    VirtualUserListOutputSLZ,
    VirtualUserLookupInputSLZ,
    VirtualUserLookupOutputSLZ,
)
from bkuser.apps.data_source.cache import DataSourceCache
from bkuser.apps.data_source.models import (
    DataSourceDepartment,
    DataSourceDepartmentUserRelation,
    DataSourceUserLeaderRelation,
)
from bkuser.apps.tenant.constants import UserLookupFieldEnum
from bkuser.apps.tenant.models import TenantDepartment, TenantUser, VirtualUserOwnerRelation
from bkuser.biz.organization import DataSourceDepartmentHandler
from bkuser.biz.tenant import TenantUserDisplayNameHandler, TenantUserHandler

logger = logging.getLogger(__name__)


class TenantUserDisplayInfoListApi(OpenApiCommonMixin, generics.ListAPIView):
    """
    批量根据用户 bk_username 获取用户展示信息
    TODO: 性能较高，只查询所需字段，后续开发 DisplayName 支持表达式配置时添加 Cache 方案
    """

    pagination_class = None

    serializer_class = TenantUserDisplayInfoListOutputSLZ

    def get_queryset(self):
        slz = TenantUserDisplayInfoListInputSLZ(data=self.request.query_params)
        slz.is_valid(raise_exception=True)
        data = slz.validated_data

        # 后续支持表达式，则需要查询表达式可配置的所有字段
        return TenantUser.objects.filter(
            id__in=data["bk_usernames"],
            tenant_id=self.tenant_id,
            data_source_id__in=self.real_data_source_ids,
        ).select_related("data_source_user")

    @swagger_auto_schema(
        tags=["open_v3.user"],
        operation_id="batch_query_user_display_info",
        operation_description="批量查询用户展示信息",
        query_serializer=TenantUserDisplayInfoListInputSLZ(),
        responses={status.HTTP_200_OK: TenantUserDisplayInfoListOutputSLZ(many=True)},
    )
    def get(self, request, *args, **kwargs):
        tenant_users = self.get_queryset()
        display_name_map = TenantUserDisplayNameHandler.batch_generate_tenant_user_display_name(tenant_users)

        return Response(
            TenantUserDisplayInfoListOutputSLZ(
                tenant_users, many=True, context={"display_name_map": display_name_map}
            ).data
        )


class TenantUserRetrieveApi(OpenApiCommonMixin, generics.RetrieveAPIView):
    """
    根据用户 bk_username 获取用户信息
    """

    lookup_url_kwarg = "id"
    serializer_class = TenantUserRetrieveOutputSLZ

    def get_queryset(self):
        return TenantUser.objects.filter(
            tenant_id=self.tenant_id, data_source_id__in=self.real_data_source_ids
        ).select_related("data_source_user")

    @swagger_auto_schema(
        tags=["open_v3.user"],
        operation_id="retrieve_user",
        operation_description="查询用户信息",
        responses={status.HTTP_200_OK: TenantUserRetrieveOutputSLZ()},
    )
    def get(self, request, *args, **kwargs):
        return self.retrieve(request, *args, **kwargs)


class TenantUserDepartmentListApi(OpenApiCommonMixin, generics.ListAPIView):
    """
    根据用户 bk_username 获取用户所在部门列表信息（支持是否包括祖先部门）
    """

    pagination_class = None

    @swagger_auto_schema(
        tags=["open_v3.user"],
        operation_id="list_user_department",
        operation_description="查询用户所在部门列表",
        query_serializer=TenantUserDepartmentListInputSLZ(),
        responses={status.HTTP_200_OK: TenantUserDepartmentListOutputSLZ(many=True)},
    )
    def get(self, request, *args, **kwargs):
        slz = TenantUserDepartmentListInputSLZ(data=self.request.query_params)
        slz.is_valid(raise_exception=True)
        data = slz.validated_data

        tenant_user = get_object_or_404(
            TenantUser.objects.filter(tenant_id=self.tenant_id, data_source_id__in=self.real_data_source_ids),
            id=kwargs["id"],
        )

        return Response(
            TenantUserDepartmentListOutputSLZ(self._get_dept_info(tenant_user, data["with_ancestors"]), many=True).data
        )

    def _get_dept_info(self, tenant_user: TenantUser, with_ancestors: bool) -> List[Dict]:
        """
        获取用户所在部门列表信息
        """
        # 根据 data_source_user 查询用户所属的数据源部门
        dept_ids = list(
            DataSourceDepartmentUserRelation.objects.filter(user=tenant_user.data_source_user).values_list(
                "department_id", flat=True
            )
        )

        # 如果该用户没有部门关系，则返回空列表
        if not dept_ids:
            return []

        # 根据 with_ancestor 需要，获取祖先部门
        ancestors_map: Dict[int, List[int]] = {}
        if with_ancestors:
            # 查询每个部门的祖先部门列表
            ancestors_map = {dept_id: DataSourceDepartmentHandler.get_dept_ancestors(dept_id) for dept_id in dept_ids}

        # 记录所有涉及的部门 ID，用于查询 租户部门 ID 和 部门 Name
        all_dept_ids = set(dept_ids)
        all_dept_ids.update({d for ancestor_ids in ancestors_map.values() for d in ancestor_ids})

        # 预加载部门对应的名称
        dept_name_map = dict(DataSourceDepartment.objects.filter(id__in=all_dept_ids).values_list("id", "name"))
        # 预加载部门对应的租户部门
        tenant_dept_map = dict(
            TenantDepartment.objects.filter(
                data_source_department_id__in=all_dept_ids, tenant_id=tenant_user.tenant_id
            ).values_list("data_source_department_id", "id")
        )

        # 组装数据
        depts = []
        for dept_id in dept_ids:
            # 若该部门不存在于租户部门中，则跳过
            if dept_id not in tenant_dept_map:
                continue

            dept = {"id": tenant_dept_map[dept_id], "name": dept_name_map[dept_id]}
            if with_ancestors:
                dept["ancestors"] = [
                    {
                        "id": tenant_dept_map[d],
                        "name": dept_name_map[d],
                    }
                    for d in ancestors_map.get(dept_id, [])
                    if d in tenant_dept_map
                ]

            depts.append(dept)

        return depts


class TenantUserLeaderListApi(OpenApiCommonMixin, generics.ListAPIView):
    """
    根据用户 bk_username 获取用户 Leader 列表信息
    """

    pagination_class = None

    serializer_class = TenantUserLeaderListOutputSLZ

    def get_queryset(self) -> QuerySet[TenantUser]:
        tenant_user = get_object_or_404(
            TenantUser.objects.filter(tenant_id=self.tenant_id, data_source_id__in=self.real_data_source_ids),
            id=self.kwargs["id"],
        )

        leader_ids = list(
            DataSourceUserLeaderRelation.objects.filter(user=tenant_user.data_source_user).values_list(
                "leader_id", flat=True
            )
        )

        return TenantUser.objects.filter(
            data_source_user_id__in=leader_ids, tenant_id=tenant_user.tenant_id
        ).select_related("data_source_user")

    @swagger_auto_schema(
        tags=["open_v3.user"],
        operation_id="list_user_leader",
        operation_description="查询用户 Leader 列表",
        responses={status.HTTP_200_OK: TenantUserLeaderListOutputSLZ(many=True)},
    )
    def get(self, request, *args, **kwargs):
        tenant_users = self.get_queryset()

        return Response(
            TenantUserLeaderListOutputSLZ(
                tenant_users,
                many=True,
                context={
                    "display_name_map": TenantUserDisplayNameHandler.batch_generate_tenant_user_display_name(
                        tenant_users
                    ),
                    "login_name_map": TenantUserHandler.batch_get_login_name(tenant_users),
                },
            ).data
        )


class TenantUserVirtualUserListApi(OpenApiCommonMixin, generics.ListAPIView):
    """
    根据用户 bk_username 获取用户负责的虚拟用户列表信息
    """

    pagination_class = None

    serializer_class = VirtualUserListOutputSLZ

    def get_queryset(self) -> QuerySet[TenantUser]:
        # 虚拟账号的责任人可为本租户实名用户或协同实名用户，需覆盖所有 REAL 类型数据源
        tenant_user = get_object_or_404(
            TenantUser.objects.filter(tenant_id=self.tenant_id, data_source_id__in=DataSourceCache.real_ids()),
            id=self.kwargs["id"],
        )

        virtual_user_ids = list(
            VirtualUserOwnerRelation.objects.filter(owner=tenant_user).values_list("tenant_user_id", flat=True)
        )
        if not virtual_user_ids:
            return TenantUser.objects.none()

        return (
            TenantUser.objects.filter(
                id__in=virtual_user_ids, tenant_id=self.tenant_id, data_source_id=self.virtual_data_source_id
            )
            .select_related("data_source_user")
            .order_by("id")
        )

    @swagger_auto_schema(
        tags=["open_v3.user"],
        operation_id="list_owner_virtual_user",
        operation_description="查询用户负责的虚拟用户列表",
        responses={status.HTTP_200_OK: VirtualUserListOutputSLZ(many=True)},
    )
    def get(self, request, *args, **kwargs):
        virtual_users = self.get_queryset()

        return Response(
            VirtualUserListOutputSLZ(
                virtual_users,
                many=True,
                context={
                    "display_name_map": TenantUserDisplayNameHandler.batch_generate_tenant_user_display_name(
                        virtual_users
                    ),
                },
            ).data
        )


class TenantUserListApi(OpenApiCommonMixin, generics.ListAPIView):
    """
    查询用户列表
    """

    pagination_class = gen_pagination_class(max_page_size=1000)

    serializer_class = TenantUserListOutputSLZ

    def get_queryset(self) -> QuerySet[TenantUser]:
        return (
            TenantUser.objects.select_related("data_source_user")
            .filter(tenant_id=self.tenant_id, data_source_id__in=self.real_data_source_ids)
            .order_by("id")
        )

    @swagger_auto_schema(
        tags=["open_v3.user"],
        operation_id="list_user",
        operation_description="查询用户列表",
        responses={status.HTTP_200_OK: TenantUserListOutputSLZ(many=True)},
    )
    def get(self, request, *args, **kwargs):
        tenant_users = self.paginate_queryset(self.get_queryset())

        slz = TenantUserListOutputSLZ(
            tenant_users,
            many=True,
            context={
                "display_name_map": TenantUserDisplayNameHandler.batch_generate_tenant_user_display_name(tenant_users),
                "login_name_map": TenantUserHandler.batch_get_login_name(tenant_users),
            },
        )

        return self.get_paginated_response(slz.data)


class TenantUserSensitiveInfoListApi(OpenApiCommonMixin, generics.ListAPIView):
    """
    根据 bk_username 批量查询用户敏感信息

    Note: 该接口为旧版 bk-cmsi 兼容接口，新版 bk-cmsi 已切换到 TenantUserContactProfileListApi
    目前需要保留该接口以保持向后兼容
    """

    pagination_class = None

    serializer_class = TenantUserSensitiveInfoListOutputSLZ

    def get_queryset(self) -> QuerySet[TenantUser]:
        slz = TenantUserSensitiveInfoListInputSLZ(data=self.request.query_params)
        slz.is_valid(raise_exception=True)
        data = slz.validated_data

        return TenantUser.objects.filter(
            id__in=data["bk_usernames"], tenant_id=self.tenant_id, data_source_id__in=self.real_data_source_ids
        ).select_related("data_source_user")

    @swagger_auto_schema(
        tags=["open_v3.user"],
        operation_id="batch_query_user_sensitive_info",
        operation_description="批量查询用户敏感信息",
        query_serializer=TenantUserSensitiveInfoListInputSLZ(),
        responses={status.HTTP_200_OK: TenantUserSensitiveInfoListOutputSLZ(many=True)},
    )
    def get(self, request, *args, **kwargs):
        return self.list(request, *args, **kwargs)


class TenantUserContactProfileListApi(OpenApiCommonMixin, generics.ListAPIView):
    """
    根据 bk_username 批量查询用户联系信息

    Note: 该接口为 bk-cmsi 专用接口,请勿直接用于其他业务场景
    """

    pagination_class = None

    serializer_class = TenantUserContactProfileListOutputSLZ

    def get_queryset(self) -> QuerySet[TenantUser]:
        slz = TenantUserContactProfileListInputSLZ(data=self.request.query_params)
        slz.is_valid(raise_exception=True)
        data = slz.validated_data

        return TenantUser.objects.filter(
            id__in=data["bk_usernames"], tenant_id=self.tenant_id, data_source_id__in=self.real_data_source_ids
        ).select_related("data_source_user")

    @swagger_auto_schema(
        tags=["open_v3.user"],
        operation_id="batch_query_user_contact_profile",
        operation_description="批量查询用户联系信息",
        query_serializer=TenantUserContactProfileListInputSLZ(),
        responses={status.HTTP_200_OK: TenantUserContactProfileListOutputSLZ(many=True)},
    )
    def get(self, request, *args, **kwargs):
        return self.list(request, *args, **kwargs)


class TenantUserLookupApi(OpenApiCommonMixin, generics.ListAPIView):
    """
    批量查询本租户的用户信息
    """

    pagination_class = None
    serializer_class = TenantUserLookupOutputSLZ

    def get_queryset(self) -> QuerySet[TenantUser]:
        slz = TenantUserLookupInputSLZ(data=self.request.query_params)
        slz.is_valid(raise_exception=True)
        data = slz.validated_data

        filter_args = {
            "tenant_id": self.tenant_id,
            "data_source_id__in": self.real_data_source_ids,
        }

        if data["lookup_field"] == UserLookupFieldEnum.LOGIN_NAME:
            filter_args["data_source_user__username__in"] = data["lookups"]
        else:
            filter_args["id__in"] = data["lookups"]

        # 仅查询本租户的实名用户
        return TenantUser.objects.filter(**filter_args).select_related("data_source_user")

    @swagger_auto_schema(
        tags=["open_v3.user"],
        operation_id="batch_lookup_user",
        operation_description="批量查询用户信息",
        query_serializer=TenantUserLookupInputSLZ(),
        responses={status.HTTP_200_OK: TenantUserLookupOutputSLZ(many=True)},
    )
    def get(self, request, *args, **kwargs):
        tenant_users = self.get_queryset()

        return Response(
            TenantUserLookupOutputSLZ(
                tenant_users,
                many=True,
                context={
                    "display_name_map": TenantUserDisplayNameHandler.batch_generate_tenant_user_display_name(
                        tenant_users
                    ),
                    "login_name_map": TenantUserHandler.batch_get_login_name(tenant_users),
                },
            ).data
        )


class VirtualUserLookupApi(OpenApiCommonMixin, generics.ListAPIView):
    """
    批量查询虚拟用户信息
    """

    pagination_class = None

    serializer_class = VirtualUserLookupOutputSLZ

    def get_queryset(self) -> QuerySet[TenantUser]:
        slz = VirtualUserLookupInputSLZ(data=self.request.query_params)
        slz.is_valid(raise_exception=True)
        data = slz.validated_data

        filter_args = {
            "tenant_id": self.tenant_id,
            "data_source_id": self.virtual_data_source_id,
        }

        if data["lookup_field"] == UserLookupFieldEnum.LOGIN_NAME:
            filter_args["data_source_user__username__in"] = data["lookups"]
        else:
            filter_args["id__in"] = data["lookups"]

        return TenantUser.objects.filter(**filter_args).select_related("data_source_user")

    @swagger_auto_schema(
        tags=["open_v3.user"],
        operation_id="batch_lookup_virtual_user",
        operation_description="批量查询虚拟用户信息",
        query_serializer=VirtualUserLookupInputSLZ(),
        responses={status.HTTP_200_OK: VirtualUserLookupOutputSLZ(many=True)},
    )
    def get(self, request, *args, **kwargs):
        tenant_users = self.get_queryset()
        display_name_map = TenantUserDisplayNameHandler.batch_generate_tenant_user_display_name(tenant_users)

        return Response(
            VirtualUserLookupOutputSLZ(tenant_users, many=True, context={"display_name_map": display_name_map}).data
        )


class VirtualUserListApi(OpenApiCommonMixin, generics.ListAPIView):
    """
    查询虚拟用户列表
    """

    serializer_class = VirtualUserListOutputSLZ

    def get_queryset(self) -> QuerySet[TenantUser]:
        return (
            TenantUser.objects.select_related("data_source_user")
            .filter(tenant_id=self.tenant_id, data_source_id=self.virtual_data_source_id)
            .order_by("id")
        )

    @swagger_auto_schema(
        tags=["open_v3.user"],
        operation_id="list_virtual_user",
        operation_description="查询虚拟用户列表",
        responses={status.HTTP_200_OK: VirtualUserListOutputSLZ(many=True)},
    )
    def get(self, request, *args, **kwargs):
        tenant_users = self.paginate_queryset(self.get_queryset())
        slz = VirtualUserListOutputSLZ(
            tenant_users,
            many=True,
            context={
                "display_name_map": TenantUserDisplayNameHandler.batch_generate_tenant_user_display_name(tenant_users),
            },
        )

        return self.get_paginated_response(slz.data)
