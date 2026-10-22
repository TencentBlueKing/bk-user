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

from django.conf import settings
from django.db.models import Q
from django.utils.translation import gettext_lazy as _
from rest_framework import generics, status
from rest_framework.response import Response

from .serializers import (
    DepartmentCreatedOutputSLZ,
    DepartmentCreateInputSLZ,
    DepartmentProfileListInputSLZ,
    DepartmentProfileOutputSLZ,
    DepartmentProfilesCreateInputSLZ,
    DepartmentSearchInputSLZ,
    DepartmentSearchOutputSLZ,
    DepartmentsWithChildrenAndAncestorsOutputSLZ,
)
from bkuser_core.api.web.utils import (
    get_category,
    get_default_category_id,
    get_department,
    get_operator,
    mask_sensitive_data
)
from bkuser_core.api.web.viewset import CustomPagination
from bkuser_core.audit.constants import OperationType
from bkuser_core.audit.utils import audit_general_log
from bkuser_core.bkiam.permissions import IAMAction, ManageDepartmentPermission, Permission, ViewDepartmentPermission
from bkuser_core.categories.models import ProfileCategory
from bkuser_core.common.error_codes import error_codes
from bkuser_core.departments.models import Department, DepartmentThroughModel
from bkuser_core.departments.signals import post_department_create
from bkuser_core.departments.validators import get_department_creation_context, validate_parent_department_enabled
from bkuser_core.profiles.constants import ProfileStatus
from bkuser_core.profiles.models import Profile


class DepartmentListCreateApi(generics.ListCreateAPIView):
    def create(self, request, *args, **kwargs):
        slz = DepartmentCreateInputSLZ(data=request.data)
        slz.is_valid(raise_exception=True)
        data = slz.validated_data
        self.department_creation_context = get_department_creation_context(request, data)

        category_id = data.get("category_id")
        if not category_id:
            category_id = get_default_category_id()
        else:
            if not ProfileCategory.objects.check_writable(category_id):
                raise error_codes.CANNOT_MANUAL_WRITE_INTO

        self.department_creation_context["category_id"] = category_id
        # category = ProfileCategory.objects.get(id=category_id)
        operator = get_operator(request)
        self.department_creation_context["operator"] = operator
        category = get_category(category_id)

        dept = {
            "name": data["name"],
            "category_id": category_id,
        }

        parent_id = data.get("parent")
        if parent_id:
            department = get_department(parent_id)
            if settings.ENABLE_IAM:
                Permission().allow_category_action(operator, IAMAction.MANAGE_DEPARTMENT, department)

            validate_parent_department_enabled(department, context=self.department_creation_context)
            dept.update({"parent": department, "order": department.get_max_order_in_children() + 1})
        else:
            if settings.ENABLE_IAM:
                Permission().allow_category_action(operator, IAMAction.MANAGE_CATEGORY, category)

            # 不传 parent 默认为根部门
            data["level"] = 0
            max_order = list(
                Department.objects.filter(enabled=True, category_id=category_id, level=0).values_list(
                    "order", flat=True
                )
            )
            max_order = max(max_order or [0])
            dept.update({"level": 0, "order": max_order + 1})

        # 同一个组织下，不能有同名子部门
        try:
            instance = Department.objects.get(
                parent_id=parent_id,
                name=data["name"],
                category_id=category_id,
            )
            # 若是已删除的，将直接启用，未删除的抛出重复错误
            if not instance.enabled:
                instance.enable()
            else:
                raise error_codes.DEPARTMENT_NAME_CONFLICT
        except Department.DoesNotExist:
            instance = Department.objects.create(**dept)

        post_department_create.send(
            sender=self, instance=instance, operator=operator, extra_values={"request": request}
        )
        return Response(DepartmentCreatedOutputSLZ(instance).data, status=status.HTTP_201_CREATED)


class DepartmentRetrieveUpdateDeleteApi(generics.RetrieveUpdateDestroyAPIView):
    lookup_url_kwarg = "id"
    queryset = Department.objects.all()

    serializer_class = DepartmentsWithChildrenAndAncestorsOutputSLZ

    permission_classes = [ManageDepartmentPermission]

    @audit_general_log(operate_type=OperationType.DELETE.value)
    def delete(self, request, *args, **kwargs):
        instance = self.get_object()
        # 当组织存在下级时无法删除
        if instance.children.filter(enabled=True).exists():
            # children.filter(enabled=True)
            raise error_codes.CANNOT_DELETE_DEPARTMENT.f(_("当前部门存在下级组织无法删除"))

        if instance.get_profiles().exists():
            raise error_codes.CANNOT_DELETE_DEPARTMENT.f(_("当前部门下存在用户无法删除"))

        instance.delete()
        return Response(status=status.HTTP_200_OK)

    @audit_general_log(operate_type=OperationType.UPDATE.value)
    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # 名称不变的情况
        if data["name"] != instance.name:
            if Department.objects.filter(parent=instance.parent, name=data["name"]).exists():
                raise error_codes.DEPARTMENT_NAME_CONFLICT

        self.perform_update(serializer)

        if getattr(instance, '_prefetched_objects_cache', None):
            # If 'prefetch_related' has been applied to a queryset, we need to
            # forcibly invalidate the prefetch cache on the instance.
            instance._prefetched_objects_cache = {}

        return Response(serializer.data)



class DepartmentSearchApi(generics.ListAPIView):
    serializer_class = DepartmentSearchOutputSLZ
    pagination_class = CustomPagination

    def get_queryset(self):
        slz = DepartmentSearchInputSLZ(data=self.request.query_params)
        slz.is_valid(raise_exception=True)
        data = slz.validated_data

        category_id = data.get("category_id")

        if settings.ENABLE_IAM:
            operator = get_operator(self.request)
            category = get_category(category_id)
            Permission().allow_category_action(operator, IAMAction.VIEW_CATEGORY, category)

        # NOTE: 这里相对原来/api/v3/departments/?category_id 的差异是 enabled=True
        return Department.objects.filter(category_id=category_id, enabled=True)


class DepartmentOperationSwitchOrderApi(generics.UpdateAPIView):
    permission_classes = [ManageDepartmentPermission]
    queryset = Department.objects.filter(enabled=True)
    lookup_url_kwarg = "id"

    # NOTE: no audit log here

    def patch(self, request, *args, **kwargs):
        instance = self.get_object()

        another_department = Department.objects.get(id=kwargs["another_id"])

        # switch
        instance.order, another_department.order = another_department.order, instance.order
        instance.save(update_fields=["order"])
        another_department.save(update_fields=["order"])

        return Response()


class DepartmentProfileListCreateApi(generics.ListCreateAPIView):
    permission_classes = [ViewDepartmentPermission]
    pagination_class = CustomPagination
    serializer_class = DepartmentProfileOutputSLZ

    queryset = Department.objects.filter()
    lookup_field = "id"

    def get_recursive_queryset(self, department):
        # 使用 DB 做 distinct 非常慢，所以先用 id 去重 TODO: 为什么差别这么大，有时间慢慢研究
        department_ids = department.get_descendants(include_self=True).values_list("id", flat=True)
        ids = DepartmentThroughModel.objects.filter(department_id__in=department_ids).values_list(
            "profile_id", flat=True
        )

        # 当后端 DB 不支持 microseconds 时 create_time 会无法准确排序
        return Profile.objects.filter(id__in=ids).exclude(enabled=False).order_by("-id")

    def get_no_recursive_queryset(self, department):
        return department.profiles.exclude(status=ProfileStatus.DELETED.value)

    def list(self, request, *args, **kwargs):
        slz = DepartmentProfileListInputSLZ(data=self.request.query_params)
        slz.is_valid(raise_exception=True)
        data = slz.validated_data

        department_id = self.kwargs["id"]
        department = get_department(department_id)
        # FIXME: change to self.get_object()

        # 原来的代码: 递归current_count, 不递归查total_count(I don't know why)
        # https://github.com/TencentBlueking/bk-user/blob/99178a35b96511c0cd4dc7c1944bc80ce2d082dd/src/saas/bkuser_shell/organization/views/departments.py#L84-L88
        # FIXME: 跟前端确认逻辑, 抹掉差异和自定义 => total_count/current_count有没有用, 没用去掉

        # NOTE: duplicated with departments.models.Department.get_profiles
        recursive = data.get("recursive")
        if not recursive:
            queryset = self.get_no_recursive_queryset(department)
            queryset_recursive = self.get_recursive_queryset(department)
        else:
            queryset = self.get_recursive_queryset(department)
            queryset_recursive = self.get_no_recursive_queryset(department)
        if data.get("username"):
            queryset = queryset.filter(username__icontains=data["username"])
            if recursive:
                queryset_recursive = queryset_recursive.filter(username__icontains=data["username"])
        if data.get("display_name"):
            queryset = queryset.filter(display_name__icontains=data["display_name"])
            if recursive:
                queryset_recursive = queryset_recursive.filter(display_name__icontains=data["display_name"])
        if data.get("email"):
            queryset = queryset.filter(email__icontains=data["email"])
            if recursive:
                queryset_recursive = queryset_recursive.filter(email__icontains=data["email"])
        if data.get("telephone"):
            queryset = queryset.filter(telephone__icontains=data["telephone"])
            if recursive:
                queryset_recursive = queryset_recursive.filter(telephone__icontains=data["telephone"])
        if data.get("status"):
            queryset = queryset.filter(status=data["status"])
            if recursive:
                queryset_recursive = queryset_recursive.filter(status=data["status"])
        if data.get("staff_status"):
            queryset = queryset.filter(staff_status=data["staff_status"])
            if recursive:
                queryset_recursive = queryset_recursive.filter(staff_status=data["staff_status"])
        if data.get("position") is not None:
            queryset = queryset.filter(position=data["position"])
            if recursive:
                queryset_recursive = queryset_recursive.filter(position=data["position"])
        if data.get("leaders"):
            leader_list = data.get("leaders").split(",")
            if leader_list[0].isdigit():
                queryset = queryset.filter(leader__id__in=leader_list)
            else:
                queryset = queryset.filter(leader__username__icontains=data["leaders"])
            if recursive:
                if leader_list[0].isdigit():
                    queryset_recursive = queryset_recursive.filter(leader__id__in=leader_list)
                else:
                    queryset_recursive = queryset_recursive.filter(leader__username__icontains=data["leaders"])
        if recursive:
            current_count = queryset_recursive.count()
        else:
            current_count = queryset.count()

        # filter by keyword
        # keyword = data.get("keyword")
        # if keyword:
        #     queryset = queryset.filter(Q(username__icontains=keyword) | Q(display_name__icontains=keyword))

        queryset = queryset.prefetch_related("departments", "leader")

        # build response
        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            count = self.paginator.page.paginator.count
            # 对邮箱和手机号进行脱敏处理
            for item in serializer.data:
                mask_sensitive_data(item)

            return Response(
                {
                    "count": count,
                    "data": serializer.data,
                    "current_count": current_count,
                }
            )

        # 没有返回合法的logo字段, "logo": "https://xxx.com/o/bk-user/static/img/logo_default.png"
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    # NOTE: here for department add profiles, it's a update for department
    @audit_general_log(operate_type=OperationType.UPDATE.value)
    def create(self, request, *args, **kwargs):
        slz = DepartmentProfilesCreateInputSLZ(data=self.request.data)
        slz.is_valid(raise_exception=True)
        data = slz.validated_data

        profile_ids = data.get("profile_id_list")

        instance = self.get_object()
        profiles = Profile.objects.filter(id__in=profile_ids)
        for profile in profiles:
            instance.add_profile(profile)

        return Response(status=status.HTTP_201_CREATED)
