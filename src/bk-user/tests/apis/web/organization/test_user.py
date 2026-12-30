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
import itertools
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

import pytest
from bkuser.apps.data_source.constants import DataSourceTypeEnum
from bkuser.apps.data_source.models import (
    DataSource,
    DataSourceDepartmentUserRelation,
    DataSourceUser,
    DataSourceUserLeaderRelation,
)
from bkuser.apps.tenant.constants import TenantUserStatus
from bkuser.apps.tenant.models import TenantDepartment, TenantUser, TenantUserCustomField, TenantUserIDRecord
from bkuser.plugins.local.models import LocalDataSourcePluginConfig
from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from django.utils.http import urlencode
from rest_framework import status

from tests.test_utils.helpers import generate_random_string

pytestmark = pytest.mark.django_db


def _create_local_data_source(tenant_id, plugin, plugin_cfg, name) -> DataSource:
    return DataSource.objects.create(
        owner_tenant_id=tenant_id,
        name=name,
        type=DataSourceTypeEnum.REAL,
        plugin=plugin,
        plugin_config=LocalDataSourcePluginConfig(**plugin_cfg),
    )


def _create_tenant_user(data_source, tenant, code, username, uid) -> TenantUser:
    ds_user = DataSourceUser.objects.create(
        data_source=data_source,
        code=code,
        username=username,
        full_name=username,
        email=f"{username}@example.com",
        phone="13500000000",
    )
    return TenantUser.objects.create(id=uid, tenant=tenant, data_source=data_source, data_source_user=ds_user)


class TestTenantUserSearchApi:
    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_single_tenant(self, api_client, random_tenant):
        resp = api_client.get(reverse("organization.tenant_user.search"), data={"keyword": "iu"})

        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 3  # noqa: PLR2004  magic number here is ok

        assert {u["username"] for u in resp.data} == {"zhaoliu", "liuqi", "yangjiu"}
        assert {u["full_name"] for u in resp.data} == {"赵六", "柳七", "杨九"}
        assert all(u["tenant_id"] == random_tenant.id for u in resp.data)
        assert all(u["status"] == "enabled" for u in resp.data)
        assert {p for u in resp.data for p in u["organization_paths"]} == {
            "公司/部门A/中心AA",
            "公司/部门A/中心AA/小组AAA",
            "公司/部门A/中心AB",
        }

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    @pytest.mark.usefixtures("_init_collaboration_users_depts")
    def test_multi_tenant(self, api_client, random_tenant, collaboration_tenant):
        resp = api_client.get(reverse("organization.tenant_user.search"), data={"keyword": "hi"})

        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 6  # noqa: PLR2004  magic number here is ok

        assert {u["username"] for u in resp.data} == {"lushi", "linshiyi", "baishier"}
        assert {u["tenant_id"] for u in resp.data} == {random_tenant.id, collaboration_tenant.id}
        assert {p for u in resp.data for p in u["organization_paths"]} == {
            "公司/部门A/中心AB/小组ABA",
            "公司/部门B/中心BA",
            "公司/部门B/中心BA/小组BAA",
        }

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_search_full_name(self, api_client, random_tenant):
        resp = api_client.get(reverse("organization.tenant_user.search"), data={"keyword": "十一"})

        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 1  # noqa: PLR2004  magic number here is ok

        assert resp.data[0]["username"] == "linshiyi"
        assert resp.data[0]["full_name"] == "林十一"

    def test_match_nothing(self, api_client):
        resp = api_client.get(reverse("organization.tenant_department.search"), data={"keyword": "2887"})
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 0

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_search_returns_data_source_id(
        self, api_client, random_tenant, bare_local_data_source, bare_local_data_source_b
    ):
        ds_a = bare_local_data_source
        ds_b = bare_local_data_source_b
        _create_tenant_user(ds_a, random_tenant, "sa", "searchuser_a", "uid_search_a")
        _create_tenant_user(ds_b, random_tenant, "sb", "searchuser_b", "uid_search_b")

        resp = api_client.get(reverse("organization.tenant_user.search"), data={"keyword": "searchuser"})
        assert resp.status_code == status.HTTP_200_OK
        assert all("data_source_id" in u for u in resp.data)
        assert {u["data_source_id"] for u in resp.data} == {ds_a.id, ds_b.id}


class TestOptionalTenantUserListApi:
    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_search_username(self, api_client, random_tenant, full_local_data_source):
        resp = api_client.get(
            reverse("organization.optional_user.list", kwargs={"data_source_id": full_local_data_source.id}),
            data={"keyword": "shi"},
        )

        assert resp.status_code == status.HTTP_200_OK
        assert {user["username"] for user in resp.data} == {"lushi", "linshiyi", "baishier"}
        assert {user["full_name"] for user in resp.data} == {"鲁十", "林十一", "白十二"}

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_search_full_name(self, api_client, random_tenant, full_local_data_source):
        resp = api_client.get(
            reverse("organization.optional_user.list", kwargs={"data_source_id": full_local_data_source.id}),
            data={"keyword": "十一"},
        )

        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 1  # noqa: PLR2004  magic number here is ok
        assert resp.data[0]["username"] == "linshiyi"
        assert resp.data[0]["full_name"] == "林十一"
        assert resp.data[0]["status"] == "enabled"
        assert resp.data[0]["organization_paths"] == ["公司/部门A/中心AB/小组ABA"]

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_search_with_excluded_user(self, api_client, random_tenant, full_local_data_source):
        baishier = TenantUser.objects.get(data_source_user__username="baishier", tenant=random_tenant)
        resp = api_client.get(
            reverse("organization.optional_user.list", kwargs={"data_source_id": full_local_data_source.id}),
            data={"keyword": "shi", "excluded_user_id": baishier.id},
        )

        assert resp.status_code == status.HTTP_200_OK
        assert {user["username"] for user in resp.data} == {"lushi", "linshiyi"}

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    @pytest.mark.usefixtures("_init_collaboration_users_depts")
    def test_exclude_other_data_sources(
        self, api_client, random_tenant, full_local_data_source, bare_local_data_source_b
    ):
        _create_tenant_user(bare_local_data_source_b, random_tenant, "ob", "baishier_b", "uid_other_ds")

        resp = api_client.get(
            reverse("organization.optional_user.list", kwargs={"data_source_id": full_local_data_source.id}),
            data={"keyword": "hi"},
        )

        assert resp.status_code == status.HTTP_200_OK
        # 协同数据源 & 同租户其他数据源中存在同名用户，但不应出现在可选列表中
        assert {u["username"] for u in resp.data} == {"lushi", "linshiyi", "baishier"}
        assert set(
            TenantUser.objects.filter(id__in=[u["id"] for u in resp.data]).values_list("data_source_id", flat=True)
        ) == {full_local_data_source.id}

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_isolated_by_data_source(
        self, api_client, random_tenant, bare_local_data_source, bare_local_data_source_b
    ):
        ds_a = bare_local_data_source
        ds_b = bare_local_data_source_b
        _create_tenant_user(ds_a, random_tenant, "ola", "opt_leader_a", "uid_opt_leader_a")
        _create_tenant_user(ds_b, random_tenant, "olb", "opt_leader_b", "uid_opt_leader_b")

        resp = api_client.get(
            reverse("organization.optional_user.list", kwargs={"data_source_id": ds_a.id}),
            data={"keyword": "opt_leader"},
        )
        assert resp.status_code == status.HTTP_200_OK
        assert {u["username"] for u in resp.data} == {"opt_leader_a"}

        resp = api_client.get(
            reverse("organization.optional_user.list", kwargs={"data_source_id": ds_b.id}),
            data={"keyword": "opt_leader"},
        )
        assert resp.status_code == status.HTTP_200_OK
        assert {u["username"] for u in resp.data} == {"opt_leader_b"}

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_reject_external_data_source(self, api_client, random_tenant, bare_general_data_source):
        resp = api_client.get(
            reverse("organization.optional_user.list", kwargs={"data_source_id": bare_general_data_source.id}),
            data={"keyword": "x"},
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST


class TestTenantUserListApi:
    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_current_tenant_root_dept(self, api_client, random_tenant, full_local_data_source):
        """测试获取本租户的用户（从根部门起）"""
        url = reverse("organization.tenant_user.list_create", kwargs={"data_source_id": full_local_data_source.id})

        # 根部门层级的用户
        resp = api_client.get(url)
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["count"] == 1  # noqa: PLR2004  magic number here is ok
        assert resp.data["results"][0]["username"] == "freedom"

        # 所有层级的用户（根部门递归）
        resp = api_client.get(url, data={"recursive": True, "department_id": 0})
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["count"] == 11  # noqa: PLR2004
        assert len(resp.data["results"]) == 10  # noqa: PLR2004

        # 所有层级的用户（根部门递归）+ 关键字搜索
        resp = api_client.get(url, data={"recursive": True, "department_id": 0, "username": "shi"})
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["count"] == 3  # noqa: PLR2004
        assert {user["username"] for user in resp.data["results"]} == {"lushi", "linshiyi", "baishier"}

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_current_tenant_sub_dept(self, api_client, random_tenant, full_local_data_source):
        """测试获取本租户的用户（从子部门起）"""
        dept_b = TenantDepartment.objects.get(data_source_department__name="部门B", tenant=random_tenant)
        url = reverse("organization.tenant_user.list_create", kwargs={"data_source_id": full_local_data_source.id})

        # 部门 B 层级的用户
        resp = api_client.get(url, data={"recursive": False, "department_id": dept_b.id})
        assert resp.status_code == status.HTTP_200_OK
        assert {user["username"] for user in resp.data["results"]} == {"wangwu"}

        # 部门 B 及其子部门的用户
        resp = api_client.get(url, data={"recursive": True, "department_id": dept_b.id})
        assert resp.status_code == status.HTTP_200_OK
        assert {user["username"] for user in resp.data["results"]} == {"wangwu", "lushi", "baishier"}

        # 部门 B 及其子部门的用户 + 关键字搜索
        resp = api_client.get(url, data={"recursive": True, "department_id": dept_b.id, "full_name": "王五"})
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["count"] == 1  # noqa: PLR2004

        wangwu = resp.data["results"][0]
        assert wangwu["username"] == "wangwu"
        assert wangwu["departments"] == ["部门A", "部门B"]

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_current_tenant_all_users(self, api_client, random_tenant):
        """租户维：指定租户在当前租户下的全部用户（不按部门树过滤）"""
        url = reverse("organization.tenant_user.list", kwargs={"tenant_id": random_tenant.id})
        resp = api_client.get(url, data={"recursive": True})
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["count"] == 11  # noqa: PLR2004
        assert len(resp.data["results"]) == 10  # noqa: PLR2004

    @pytest.mark.usefixtures("_init_collaboration_users_depts")
    def test_collaboration_tenant(self, api_client, random_tenant, collaboration_tenant):
        """租户维：获取协同租户在当前租户下的用户"""
        url = reverse("organization.tenant_user.list", kwargs={"tenant_id": collaboration_tenant.id})
        resp = api_client.get(url, data={"recursive": True})
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["count"] == 11  # noqa: PLR2004
        assert len(resp.data["results"]) == 10  # noqa: PLR2004

        # 虽然李四在部门 A & 中心 AA 中，但是同一个人，只有一条记录
        resp = api_client.get(url, data={"recursive": True, "full_name": "李四"})
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["count"] == 1  # noqa: PLR2004
        assert resp.data["results"][0]["username"] == "lisi"

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_filter_by_email(self, api_client, random_tenant, full_local_data_source):
        """测试通过邮箱过滤用户"""
        url = reverse("organization.tenant_user.list_create", kwargs={"data_source_id": full_local_data_source.id})
        resp = api_client.get(url, data={"recursive": True, "department_id": 0, "email": "wangwu"})
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["count"] == 1  # noqa: PLR2004
        assert resp.data["results"][0]["username"] == "wangwu"

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_filter_by_phone(self, api_client, random_tenant, full_local_data_source):
        """测试通过手机号过滤用户"""
        url = reverse("organization.tenant_user.list_create", kwargs={"data_source_id": full_local_data_source.id})
        resp = api_client.get(url, data={"recursive": True, "department_id": 0, "phone": "13512345673"})
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["count"] == 1  # noqa: PLR2004
        assert resp.data["results"][0]["username"] == "wangwu"

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_filter_by_status(self, api_client, random_tenant, full_local_data_source):
        """测试通过状态过滤用户"""
        url = reverse("organization.tenant_user.list_create", kwargs={"data_source_id": full_local_data_source.id})

        # 先禁用一个用户
        lisi = TenantUser.objects.get(data_source_user__username="lisi", tenant=random_tenant)
        lisi.status = TenantUserStatus.DISABLED
        lisi.save()

        # 过滤启用状态的用户
        resp = api_client.get(url, data={"recursive": True, "department_id": 0, "status": TenantUserStatus.ENABLED})
        assert resp.status_code == status.HTTP_200_OK
        assert all(user["status"] == "enabled" for user in resp.data["results"])

        # 过滤禁用状态的用户
        resp = api_client.get(url, data={"recursive": True, "department_id": 0, "status": TenantUserStatus.DISABLED})
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["count"] == 1  # noqa: PLR2004
        assert resp.data["results"][0]["username"] == "lisi"

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_filter_by_created_at_range(self, api_client, random_tenant, full_local_data_source):
        """测试通过创建时间范围过滤用户"""
        url = reverse("organization.tenant_user.list_create", kwargs={"data_source_id": full_local_data_source.id})

        now = timezone.now()
        # 查询过去一天内创建的用户
        resp = api_client.get(
            url,
            data={
                "recursive": True,
                "department_id": 0,
                "created_at_start": (now - datetime.timedelta(days=1)).isoformat(),
                "created_at_end": now.isoformat(),
            },
        )
        assert resp.status_code == status.HTTP_200_OK
        # 测试数据刚创建，应该都能查到
        assert resp.data["count"] >= 1

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_filter_created_at_invalid_range(self, api_client, random_tenant, full_local_data_source):
        """测试创建时间范围校验：开始时间不能大于结束时间"""
        url = reverse("organization.tenant_user.list_create", kwargs={"data_source_id": full_local_data_source.id})

        now = timezone.now()
        resp = api_client.get(
            url,
            data={
                "recursive": True,
                "department_id": 0,
                "created_at_start": now.isoformat(),
                "created_at_end": (now - datetime.timedelta(days=1)).isoformat(),
            },
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "创建时间的开始时间不能大于结束时间" in resp.data["message"]

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_filter_users_by_data_source(
        self,
        api_client,
        random_tenant,
        full_local_data_source,
        bare_local_data_source_b,
        local_ds_plugin,
        local_ds_plugin_cfg,
    ):
        ds_a = _create_local_data_source(random_tenant.id, local_ds_plugin, local_ds_plugin_cfg, "本地数据源A")
        ds_b = bare_local_data_source_b
        _create_tenant_user(ds_a, random_tenant, "ua", "user_a", "uid_user_a")
        _create_tenant_user(ds_b, random_tenant, "ub", "user_b", "uid_user_b")

        resp = api_client.get(
            reverse("organization.tenant_user.list_create", kwargs={"data_source_id": ds_a.id}),
            data={"recursive": True, "department_id": 0},
        )
        assert resp.status_code == status.HTTP_200_OK
        assert {u["data_source_id"] for u in resp.data["results"]} == {ds_a.id}
        assert {u["username"] for u in resp.data["results"]} == {"user_a"}

        resp = api_client.get(
            reverse("organization.tenant_user.list_create", kwargs={"data_source_id": ds_b.id}),
            data={"recursive": True, "department_id": 0},
        )
        assert resp.status_code == status.HTTP_200_OK
        assert {u["data_source_id"] for u in resp.data["results"]} == {ds_b.id}
        assert {u["username"] for u in resp.data["results"]} == {"user_b"}

        # 租户维列表覆盖该租户下全部实名源用户
        resp = api_client.get(
            reverse("organization.tenant_user.list", kwargs={"tenant_id": random_tenant.id}),
            data={"recursive": True},
        )
        assert resp.status_code == status.HTTP_200_OK
        assert {u["data_source_id"] for u in resp.data["results"]} == {
            ds_a.id,
            ds_b.id,
            full_local_data_source.id,
        }

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_unknown_data_source_id_returns_empty(self, api_client, random_tenant):
        resp = api_client.get(
            reverse("organization.tenant_user.list_create", kwargs={"data_source_id": 0}),
            data={"recursive": True, "department_id": 0},
        )

        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["count"] == 0
        assert resp.data["results"] == []


class TestTenantUserCreateApi:
    @pytest.fixture
    def tenant_user_data(self, random_tenant) -> Dict[str, Any]:
        username = generate_random_string()
        return {
            "username": username,
            "full_name": "这里放一个姓名",
            "email": f"{username}@example.com",
            "phone": "12345678901",
            "phone_country_code": "86",
            "extras": {
                f"{random_tenant.id}_age": 18,
                f"{random_tenant.id}_gender": "male",
                f"{random_tenant.id}_region": "shenzhen",
                f"{random_tenant.id}_hobbies": ["shopping", "reading"],
            },
            "department_ids": [],
            "leader_ids": [],
        }

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_standard(self, api_client, full_local_data_source, random_tenant, tenant_user_data):
        # 在部门 B 下放一个新用户，设置其 leader 为 wangwu
        dept_b = TenantDepartment.objects.get(data_source_department__name="部门B", tenant=random_tenant)
        wangwu = TenantUser.objects.get(data_source_user__username="wangwu", tenant=random_tenant)
        tenant_user_data.update({"department_ids": [dept_b.id], "leader_ids": [wangwu.id]})

        resp = api_client.post(
            reverse("organization.tenant_user.list_create", kwargs={"data_source_id": full_local_data_source.id}),
            data=tenant_user_data,
        )

        assert resp.status_code == status.HTTP_201_CREATED

        username = tenant_user_data["username"]
        tenant_user = TenantUser.objects.get(id=resp.data["id"])
        assert tenant_user.data_source_user.username == username

        # 检查存在 部门 B -> 新用户的关联边
        assert DataSourceDepartmentUserRelation.objects.filter(
            user_id=tenant_user.data_source_user_id, department_id=dept_b.data_source_department_id
        ).exists()
        # 检查存在 wangwu -> 新用户的关联边
        assert DataSourceUserLeaderRelation.objects.filter(
            user_id=tenant_user.data_source_user_id, leader_id=wangwu.data_source_user_id
        ).exists()
        # 租户用户 ID 会被记录，以便后续复用
        assert TenantUserIDRecord.objects.filter(
            tenant=random_tenant,
            data_source=full_local_data_source,
            code=tenant_user.data_source_user.code,
        ).exists()

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_invalid_username(self, api_client, random_tenant, tenant_user_data, full_local_data_source):
        url = reverse("organization.tenant_user.list_create", kwargs={"data_source_id": full_local_data_source.id})

        tenant_user_data["username"] = "%%%"
        resp = api_client.post(url, data=tenant_user_data)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "不符合 用户名 的命名规范" in resp.data["message"]

        tenant_user_data["username"] = "wangwu"
        resp = api_client.post(url, data=tenant_user_data)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "用户名 wangwu 已存在" in resp.data["message"]

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_invalid_department_ids(self, api_client, random_tenant, tenant_user_data, full_local_data_source):
        url = reverse("organization.tenant_user.list_create", kwargs={"data_source_id": full_local_data_source.id})

        tenant_user_data["department_ids"] = [-1]
        resp = api_client.post(url, data=tenant_user_data)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "指定的部门 {-1} 不存在" in resp.data["message"]

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_invalid_leader_ids(self, api_client, random_tenant, tenant_user_data, full_local_data_source):
        url = reverse("organization.tenant_user.list_create", kwargs={"data_source_id": full_local_data_source.id})

        tenant_user_data["leader_ids"] = ["not_exists"]
        resp = api_client.post(url, data=tenant_user_data)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "指定的直属上级 not_exists 不存在" in resp.data["message"]

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_invalid_extras(self, api_client, random_tenant, tenant_user_data, full_local_data_source):
        url = reverse("organization.tenant_user.list_create", kwargs={"data_source_id": full_local_data_source.id})

        tenant_user_data["extras"] = {"invalid": "invalid"}
        resp = api_client.post(url, data=tenant_user_data)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "提供的自定义字段数据与租户自定义字段不匹配" in resp.data["message"]

    @pytest.mark.parametrize(
        ("logo_data"),
        [
            (""),
            ("data:image/jpeg;base64,QAAD/2wBDAAMCAgMCAgMDAwMEAwMEBQoMDAsKCwsNDhIQDQ4ERMUFRUVDA8XGBYUGBIU"),
            ("data:image/png;base64,QAAD/2wBDAAMCAgMCAgMDAwMEAwMEBQoMDAsKCwsNDhIQDQ4ERMUFRUVDA8XGBYUGBIU"),
        ],
    )
    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_legal_logo(self, api_client, random_tenant, tenant_user_data, logo_data, full_local_data_source):
        url = reverse("organization.tenant_user.list_create", kwargs={"data_source_id": full_local_data_source.id})

        tenant_user_data["logo"] = logo_data
        resp = api_client.post(url, data=tenant_user_data)
        assert resp.status_code == status.HTTP_201_CREATED

    @pytest.mark.parametrize(
        ("logo_data"),
        [
            ("data:image/gif;base64,QAAD/2wBDAAMCAgMCAgMDAwMEAwMEBQoMDAsKCwsNDhIQDQ4ERMUFRUVDA8XGBYUGBIU"),
            ("data:application/zip;base64,QAAD/2wBDAAMCAgMCAgMDAwMEAwMEBQoMDAsKCwsNDhIQDQ4ERMUFRUVDA8XGBYUGBIU"),
        ],
    )
    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_illegal_logo(self, api_client, random_tenant, tenant_user_data, logo_data, full_local_data_source):
        url = reverse("organization.tenant_user.list_create", kwargs={"data_source_id": full_local_data_source.id})

        tenant_user_data["logo"] = logo_data
        resp = api_client.post(url, data=tenant_user_data)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "Logo 文件只能为 png 或 jpg 格式" in resp.data["message"]


class TestTenantUserUpdateApi:
    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_update(self, api_client, random_tenant):
        # 正常的情况
        tenant_user_data: Dict[str, Any] = {
            "username": "wangwu-pro-max",
            "full_name": "这里放一个姓名",
            "email": "wangwu@example.com",
            "phone": "12345678901",
            "phone_country_code": "86",
            "extras": {
                f"{random_tenant.id}_age": 18,
                f"{random_tenant.id}_gender": "male",
                f"{random_tenant.id}_region": "shenzhen",
                f"{random_tenant.id}_hobbies": ["reading", "shopping"],
            },
            "department_ids": [],
            "leader_ids": [],
        }

        wangwu = TenantUser.objects.get(data_source_user__username="wangwu", tenant=random_tenant)
        url = reverse("organization.tenant_user.retrieve_update_destroy", kwargs={"id": wangwu.id})
        resp = api_client.put(url, data=tenant_user_data)
        assert resp.status_code == status.HTTP_204_NO_CONTENT

        # 修改不能编辑的字段
        TenantUserCustomField.objects.filter(
            tenant=random_tenant,
            name=f"{random_tenant.id}_age",
        ).update(manager_editable=False)

        tenant_user_data["extras"].update(
            {
                f"{random_tenant.id}_age": 19,
                f"{random_tenant.id}_region": "beijing",
            }
        )

        resp = api_client.put(url, data=tenant_user_data)
        # 能成功，但是 DB 中的数据不会更新
        assert resp.status_code == status.HTTP_204_NO_CONTENT

        wangwu.refresh_from_db()
        extras = wangwu.data_source_user.extras
        assert extras[f"{random_tenant.id}_age"] == 18  # noqa: PLR2004  magic number here is ok
        assert extras[f"{random_tenant.id}_region"] == "beijing"

        # 把自己设置为自己的 leader
        tenant_user_data["leader_ids"] = [wangwu.id]
        resp = api_client.put(url, data=tenant_user_data)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "不能设置自己为自己的直接上级" in resp.data["message"]

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_update_current_expired_date(self, api_client, random_tenant):
        tenant_user_data: Dict[str, Any] = {
            "username": "wangwu-pro-max",
            "full_name": "这里放一个姓名",
            "email": "wangwu@example.com",
            "phone": "12345678901",
            "phone_country_code": "86",
            "extras": {
                f"{random_tenant.id}_age": 18,
                f"{random_tenant.id}_gender": "male",
                f"{random_tenant.id}_region": "shenzhen",
                f"{random_tenant.id}_hobbies": ["reading", "shopping"],
            },
            "department_ids": [],
            "leader_ids": [],
        }

        wangwu = TenantUser.objects.get(data_source_user__username="wangwu", tenant=random_tenant)
        tenant_user_data["account_expired_at"] = wangwu.account_expired_at
        url = reverse("organization.tenant_user.retrieve_update_destroy", kwargs={"id": wangwu.id})
        resp = api_client.put(url, data=tenant_user_data)
        assert resp.status_code == status.HTTP_204_NO_CONTENT

    @pytest.mark.parametrize(
        ("time_diff"),
        [(None), (datetime.timedelta(minutes=10)), (datetime.timedelta(days=365))],
    )
    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_update_valid_expired_date(self, api_client, random_tenant, time_diff):
        tenant_user_data: Dict[str, Any] = {
            "username": "wangwu-pro-max",
            "full_name": "这里放一个姓名",
            "email": "wangwu@example.com",
            "phone": "12345678901",
            "phone_country_code": "86",
            "extras": {
                f"{random_tenant.id}_age": 18,
                f"{random_tenant.id}_gender": "male",
                f"{random_tenant.id}_region": "shenzhen",
                f"{random_tenant.id}_hobbies": ["reading", "shopping"],
            },
            "department_ids": [],
            "leader_ids": [],
        }

        if time_diff:
            tenant_user_data["account_expired_at"] = datetime.datetime.now() + time_diff

        wangwu = TenantUser.objects.get(data_source_user__username="wangwu", tenant=random_tenant)
        url = reverse("organization.tenant_user.retrieve_update_destroy", kwargs={"id": wangwu.id})
        resp = api_client.put(url, data=tenant_user_data)
        assert resp.status_code == status.HTTP_204_NO_CONTENT

    @pytest.mark.parametrize(
        ("time_diff"),
        [(datetime.timedelta(minutes=10)), (datetime.timedelta(days=365))],
    )
    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_update_invalid_expired_date(self, api_client, random_tenant, time_diff):
        tenant_user_data: Dict[str, Any] = {
            "username": "wangwu-pro-max",
            "full_name": "这里放一个姓名",
            "email": "wangwu@example.com",
            "phone": "12345678901",
            "phone_country_code": "86",
            "extras": {
                f"{random_tenant.id}_age": 18,
                f"{random_tenant.id}_gender": "male",
                f"{random_tenant.id}_region": "shenzhen",
                f"{random_tenant.id}_hobbies": ["reading", "shopping"],
            },
            "department_ids": [],
            "leader_ids": [],
        }

        tenant_user_data["account_expired_at"] = datetime.datetime.now() - time_diff

        wangwu = TenantUser.objects.get(data_source_user__username="wangwu", tenant=random_tenant)
        url = reverse("organization.tenant_user.retrieve_update_destroy", kwargs={"id": wangwu.id})
        resp = api_client.put(url, data=tenant_user_data)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST


class TestTenantUserAccountExpiredAtUpdateApi:
    @pytest.mark.parametrize(
        ("time_diff"),
        [(datetime.timedelta(minutes=10)), (datetime.timedelta(days=365))],
    )
    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_update_valid_expired_date_only(self, api_client, random_tenant, time_diff):
        tenant_user_data: Dict[str, Any] = {"account_expired_at": datetime.datetime.now() + time_diff}

        wangwu = TenantUser.objects.get(data_source_user__username="wangwu", tenant=random_tenant)
        url = reverse("organization.tenant_user.update_account_expired_at", kwargs={"id": wangwu.id})
        resp = api_client.put(url, data=tenant_user_data)
        assert resp.status_code == status.HTTP_204_NO_CONTENT

    @pytest.mark.parametrize(
        ("time_diff"),
        [(None), (datetime.timedelta(minutes=10)), (datetime.timedelta(days=365))],
    )
    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_update_invalid_expired_date_only(self, api_client, random_tenant, time_diff):
        tenant_user_data: Dict[str, Any] = {}

        # 仅更新过期日期时字段不能为空
        if time_diff:
            tenant_user_data["account_expired_at"] = datetime.datetime.now() - time_diff

        wangwu = TenantUser.objects.get(data_source_user__username="wangwu", tenant=random_tenant)
        url = reverse("organization.tenant_user.update_account_expired_at", kwargs={"id": wangwu.id})
        resp = api_client.put(url, data=tenant_user_data)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST


class TestTenantUserRetrieveApi:
    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_standard(self, api_client, random_tenant):
        # lushi 属于小组 ABA & 中心 BA，有 maiba 和 wangwu 两个 leader
        lushi = TenantUser.objects.get(data_source_user__username="lushi", tenant=random_tenant)
        resp = api_client.get(reverse("organization.tenant_user.retrieve_update_destroy", kwargs={"id": lushi.id}))

        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["username"] == "lushi"
        assert {dept["name"] for dept in resp.data["departments"]} == {"中心BA", "小组ABA"}
        assert {dept["organization_path"] for dept in resp.data["departments"]} == {
            "公司/部门A/中心AB/小组ABA",
            "公司/部门B/中心BA",
        }
        assert {ld["username"] for ld in resp.data["leaders"]} == {"wangwu", "maiba"}

        # 语言和时区字段应为默认值
        assert resp.data["language"] == "zh-cn"
        assert resp.data["time_zone"] == "Asia/Shanghai"

    @pytest.mark.usefixtures("_init_collaboration_users_depts")
    def test_collaboration_tenant(
        self,
        api_client,
        random_tenant,
        collaboration_tenant,
        random_tenant_custom_fields,
        collaboration_tenant_custom_fields,
    ):
        lushi = TenantUser.objects.get(data_source_user__username="lushi", tenant=random_tenant)
        # 初始化源租户自定义字段信息（使用默认值）
        lushi.data_source_user.extras = {f.name: f.default for f in collaboration_tenant_custom_fields}
        lushi.data_source_user.save()

        resp = api_client.get(reverse("organization.tenant_user.retrieve_update_destroy", kwargs={"id": lushi.id}))

        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["username"] == "lushi"
        # 字段默认值都是一样的，只是 name 不同，初始化的是包含协同租户 ID 的 name，这里拿到的是
        # 包含当前租户 Id 的 name（需要注意的是，hobbies 字段在协同策略中没配置映射，因此这里不会有）
        assert resp.data["extras"] == {
            f.name: f.default for f in random_tenant_custom_fields if "hobbies" not in f.name
        }

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    @pytest.mark.usefixtures("_init_tenant_users_identity_infos")
    def test_password_expired_at_display(self, api_client, random_tenant):
        """测试本地数据源用户的密码过期时间显示"""
        lushi = TenantUser.objects.get(data_source_user__username="lushi", tenant=random_tenant)
        resp = api_client.get(reverse("organization.tenant_user.retrieve_update_destroy", kwargs={"id": lushi.id}))

        assert resp.status_code == status.HTTP_200_OK
        assert "password_expired_at" in resp.data
        expired_at_str = resp.data["password_expired_at"]
        expired_at = datetime.datetime.strptime(expired_at_str, settings.REST_FRAMEWORK["DATETIME_FORMAT"])
        # 预期时间
        expected_time = timezone.now() + datetime.timedelta(days=3)

        # 允许的误差最大为 10 分钟
        assert abs(expired_at - expected_time) < datetime.timedelta(minutes=10)


class TestTenantUserDestroyApi:
    @pytest.mark.usefixtures("_init_tenant_users_depts")
    @pytest.mark.usefixtures("_init_collaboration_users_depts")
    def test_standard(self, api_client, random_tenant, collaboration_tenant):
        cur_tenant_wangwu = TenantUser.objects.get(
            data_source_user__username="wangwu",
            data_source__owner_tenant_id=random_tenant.id,
            tenant=random_tenant,
        )

        resp = api_client.delete(
            reverse(
                "organization.tenant_user.retrieve_update_destroy",
                kwargs={"id": cur_tenant_wangwu.id},
            )
        )
        assert resp.status_code == status.HTTP_204_NO_CONTENT

        collaboration_tenant_wangwu = TenantUser.objects.get(
            data_source_user__username="wangwu",
            data_source__owner_tenant_id=collaboration_tenant.id,
            tenant=random_tenant,
        )
        resp = api_client.delete(
            reverse(
                "organization.tenant_user.retrieve_update_destroy",
                kwargs={"id": collaboration_tenant_wangwu.id},
            )
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "仅可删除非协同产生的租户用户" in resp.data["message"]


class TestTenantUserOrganizationPathListApi:
    """测试获取租户的组织架构路径"""

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_standard(self, api_client, random_tenant):
        lushi = TenantUser.objects.get(data_source_user__username="lushi", tenant=random_tenant)
        resp = api_client.get(reverse("organization.tenant_user.organization_path.list", kwargs={"id": lushi.id}))

        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["organization_paths"] == ["公司/部门A/中心AB/小组ABA", "公司/部门B/中心BA"]


class TestTenantUserStatusUpdateApi:
    """测试切换用户状态"""

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_standard(self, api_client, random_tenant):
        lisi = TenantUser.objects.get(data_source_user__username="lisi", tenant=random_tenant)
        url = reverse("organization.tenant_user.status.update", kwargs={"id": lisi.id})

        # 默认是启用，切换一次变成禁用
        resp = api_client.put(url)
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["status"] == "disabled"

        # 切换一次变成启用
        resp = api_client.put(url)
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["status"] == "enabled"


class TestTenantUserBatchCreateAndPreviewApi:
    """测试快速录入（批量创建）用户 * 预览 API"""

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_preview_optional_custom_fields_and_trailing_separator(
        self, api_client, random_tenant, random_tenant_custom_fields, full_local_data_source
    ):
        company = TenantDepartment.objects.get(data_source_department__name="公司", tenant=random_tenant)
        url = reverse(
            "organization.tenant_user.batch_create_preview", kwargs={"data_source_id": full_local_data_source.id}
        )
        age, gender, region, hobbies = random_tenant_custom_fields
        TenantUserCustomField.objects.filter(pk=age.pk).update(required=False, default=0)
        TenantUserCustomField.objects.filter(pk=gender.pk).update(required=False, default="")
        TenantUserCustomField.objects.filter(pk=hobbies.pk).update(required=False, default=[])

        # 必填仅剩 username / full_name / email / region，且兼容行尾多余分隔符
        data = {"user_infos": ["star, Star, star@m.com, 北京,"], "department_id": company.id}
        resp = api_client.post(url, data=data)
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data[0]["extras"] == {
            age.name: 0,
            gender.name: "",
            region.name: "北京",
            hobbies.name: [],
        }

    @pytest.fixture
    def raw_user_infos(self) -> List[str]:
        # username full_name email age gender region hobbies
        return [
            "star, Star, trailblazer@railway.com, 1, 女, Nameless, 跳舞/采集/旅游",
            "kafka, Kafka, kafka@railway.com, 32, 女, StarCoreHunter, 购物/狩猎",
            "sam, FireFly, sam@railway.com, 23, 女, StarCoreHunter, 唱歌/吃饭/睡觉",
            "404, SilverWolf, 404@railway.com, 16, 女, StarCoreHunter, 游戏/骇入",
            "dotKnifeBoy, Blade, blade@railway.com, 48, 男, StarCoreHunter, 学习/驾驶",
        ]

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_preview(
        self, api_client, random_tenant, random_tenant_custom_fields, raw_user_infos, full_local_data_source
    ):
        company = TenantDepartment.objects.get(data_source_department__name="公司", tenant=random_tenant)
        age_field, gender_field, region_field, hobbies_field = random_tenant_custom_fields

        resp = api_client.post(
            reverse(
                "organization.tenant_user.batch_create_preview",
                kwargs={"data_source_id": full_local_data_source.id},
            ),
            data={"user_infos": raw_user_infos, "department_id": company.id},
        )

        assert resp.status_code == status.HTTP_200_OK
        assert resp.data == [
            {
                "username": "star",
                "full_name": "Star",
                "email": "trailblazer@railway.com",
                "phone": "",
                "phone_country_code": "",
                "extras": {
                    age_field.name: 1,
                    gender_field.name: "female",
                    region_field.name: "Nameless",
                    hobbies_field.name: ["dancing", "collecting", "traveling"],
                },
            },
            {
                "username": "kafka",
                "full_name": "Kafka",
                "email": "kafka@railway.com",
                "phone": "",
                "phone_country_code": "",
                "extras": {
                    age_field.name: 32,
                    gender_field.name: "female",
                    region_field.name: "StarCoreHunter",
                    hobbies_field.name: ["shopping", "hunting"],
                },
            },
            {
                "username": "sam",
                "full_name": "FireFly",
                "email": "sam@railway.com",
                "phone": "",
                "phone_country_code": "",
                "extras": {
                    age_field.name: 23,
                    gender_field.name: "female",
                    region_field.name: "StarCoreHunter",
                    hobbies_field.name: ["singing", "eating", "sleeping"],
                },
            },
            {
                "username": "404",
                "full_name": "SilverWolf",
                "email": "404@railway.com",
                "phone": "",
                "phone_country_code": "",
                "extras": {
                    age_field.name: 16,
                    gender_field.name: "female",
                    region_field.name: "StarCoreHunter",
                    hobbies_field.name: ["gaming", "hacking"],
                },
            },
            {
                "username": "dotKnifeBoy",
                "full_name": "Blade",
                "email": "blade@railway.com",
                "phone": "",
                "phone_country_code": "",
                "extras": {
                    age_field.name: 48,
                    gender_field.name: "male",
                    region_field.name: "StarCoreHunter",
                    hobbies_field.name: ["studying", "driving"],
                },
            },
        ]

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_create(
        self, api_client, random_tenant, random_tenant_custom_fields, raw_user_infos, full_local_data_source
    ):
        company = TenantDepartment.objects.get(data_source_department__name="公司", tenant=random_tenant)
        age_field, gender_field, region_field, hobbies_field = random_tenant_custom_fields

        resp = api_client.post(
            reverse("organization.tenant_user.batch_create", kwargs={"data_source_id": full_local_data_source.id}),
            data={"user_infos": raw_user_infos, "department_id": company.id},
        )
        assert resp.status_code == status.HTTP_204_NO_CONTENT

        relations = DataSourceDepartmentUserRelation.objects.filter(department_id=company.data_source_department_id)
        assert {r.user.username for r in relations} == {"star", "kafka", "sam", "404", "dotKnifeBoy", "zhangsan"}

        fire_fly = TenantUser.objects.get(data_source_user__username="sam", tenant=random_tenant).data_source_user
        assert fire_fly.full_name == "FireFly"
        assert fire_fly.email == "sam@railway.com"
        assert fire_fly.extras == {
            age_field.name: 23,
            gender_field.name: "female",
            region_field.name: "StarCoreHunter",
            hobbies_field.name: ["singing", "eating", "sleeping"],
        }

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_invalid_case(
        self, api_client, random_tenant, random_tenant_custom_fields, raw_user_infos, full_local_data_source
    ):
        url = reverse("organization.tenant_user.batch_create", kwargs={"data_source_id": full_local_data_source.id})
        company = TenantDepartment.objects.get(data_source_department__name="公司", tenant=random_tenant)

        raw_user_infos.append("dotKnifeBoy, Blade, blade@railway.com, 48, 男, StarCoreHunter, 学习/驾驶")
        resp = api_client.post(url, data={"user_infos": raw_user_infos, "department_id": company.id})
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "用户名 dotknifeboy 重复" in resp.data["message"]

        raw_user_infos[-1] = "lisi, 李四, lisi@m.com, 55, 男, shenzhen, 阅读/驾驶"
        resp = api_client.post(url, data={"user_infos": raw_user_infos, "department_id": company.id})
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "用户名 lisi 已存在" in resp.data["message"]

        raw_user_infos[-1] = "meishisan, 梅十三, meishisan@m.com, 55, 男, shenzhen"
        resp = api_client.post(url, data={"user_infos": raw_user_infos, "department_id": company.id})
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "第 6 行，用户信息格式不正确，预期 7 个字段，实际 6 个字段" in resp.data["message"]

        raw_user_infos[-1] = "aiwu, 艾五, aiwu@m.com, 55, helicopter, shenzhen, 阅读/驾驶"
        resp = api_client.post(url, data={"user_infos": raw_user_infos, "department_id": company.id})
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "helicopter 不在可选项" in resp.data["message"]

        raw_user_infos[-1] = "aiwu, 艾五, aiwu@m.com, 55, 男, shenzhen, 跳跃/驾驶"
        resp = api_client.post(url, data={"user_infos": raw_user_infos, "department_id": company.id})
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "不在可选项" in resp.data["message"]

        raw_user_infos[-1] = "aiwu, 艾五, aiwu@m.com, 1k, 男, shenzhen, 阅读/驾驶"
        resp = api_client.post(url, data={"user_infos": raw_user_infos, "department_id": company.id})
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "值 1k 不是合法数字" in resp.data["message"]

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_department_from_other_data_source(
        self,
        api_client,
        random_tenant,
        random_tenant_custom_fields,
        raw_user_infos,
        full_local_data_source,
        local_ds_plugin,
        local_ds_plugin_cfg,
    ):
        other_ds = _create_local_data_source(random_tenant.id, local_ds_plugin, local_ds_plugin_cfg, "本地数据源B")
        company = TenantDepartment.objects.get(data_source_department__name="公司", tenant=random_tenant)

        for url_name in ["organization.tenant_user.batch_create_preview", "organization.tenant_user.batch_create"]:
            resp = api_client.post(
                reverse(url_name, kwargs={"data_source_id": other_ds.id}),
                data={"user_infos": raw_user_infos, "department_id": company.id},
            )
            assert resp.status_code == status.HTTP_400_BAD_REQUEST
            assert "指定的租户部门不存在" in resp.data["message"]

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_duplicate_unique_custom_field_in_same_batch(
        self, api_client, random_tenant, random_tenant_custom_fields, full_local_data_source
    ):
        url = reverse("organization.tenant_user.batch_create", kwargs={"data_source_id": full_local_data_source.id})
        company = TenantDepartment.objects.get(data_source_department__name="公司", tenant=random_tenant)
        TenantUserCustomField.objects.filter(tenant=random_tenant, name=f"{random_tenant.id}_age").update(unique=True)

        resp = api_client.post(
            url,
            data={
                "user_infos": [
                    "batch_u1, 用户1, u1@m.com, 0, 男, shenzhen, 阅读",
                    "batch_u2, 用户2, u2@m.com, 0, 男, shanghai, 驾驶",
                ],
                "department_id": company.id,
            },
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "不满足唯一性要求" in resp.data["message"]


class TestTenantUserBatchDeleteApi:
    """测试批量删除租户用户"""

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_layoffs(self, api_client, random_tenant, full_local_data_source):
        user_codes = ["zhangsan", "lisi", "wangwu", "liuqi", "lushi", "linshiyi", "baishier"]
        user_ids = TenantUser.objects.filter(
            tenant=random_tenant,
            data_source_user__code__in=user_codes,
        ).values_list("id", flat=True)

        resp = api_client.delete(
            reverse("organization.tenant_user.batch_delete", kwargs={"data_source_id": full_local_data_source.id}),
            QUERY_STRING=urlencode({"user_ids": ",".join(user_ids)}, doseq=True),
        )
        assert resp.status_code == status.HTTP_204_NO_CONTENT

        assert not TenantUser.objects.filter(id__in=user_ids).exists()
        assert not DataSourceUser.objects.filter(code__in=user_codes).exists()
        assert not DataSourceDepartmentUserRelation.objects.filter(user__code__in=user_codes).exists()
        assert not DataSourceDepartmentUserRelation.objects.filter(user__code__in=user_codes).exists()
        assert not DataSourceUserLeaderRelation.objects.filter(user__code__in=user_codes).exists()
        assert not DataSourceUserLeaderRelation.objects.filter(leader__code__in=user_codes).exists()


class TestTenantUserBatchUpdateAccountExpiredAtApi:
    """测试批量修改租户用户账号过期时间"""

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_update_valid_expired_at(self, api_client, random_tenant):
        user_codes = ["zhangsan", "lisi", "wangwu", "liuqi", "lushi", "linshiyi", "baishier"]
        user_ids = TenantUser.objects.filter(
            tenant=random_tenant,
            data_source_user__code__in=user_codes,
        ).values_list("id", flat=True)

        # 将账号续期至一年后
        account_expired_at = datetime.datetime.now() + datetime.timedelta(days=365)

        resp = api_client.put(
            reverse("organization.tenant_user.account_expired_at.batch_update"),
            data={"user_ids": user_ids, "account_expired_at": account_expired_at},
        )
        assert resp.status_code == status.HTTP_204_NO_CONTENT

        # 数据库里的时间是带有时区信息的，所以这里需要加上默认时区信息后再进行比对
        account_expired_at_with_tz = account_expired_at.replace(tzinfo=ZoneInfo(settings.TIME_ZONE))
        assert all(
            tenant_user.account_expired_at == account_expired_at_with_tz
            for tenant_user in TenantUser.objects.filter(id__in=user_ids)
        )

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_update_invalid_expired_at(self, api_client, random_tenant):
        user_codes = ["zhangsan", "lisi"]
        user_ids = TenantUser.objects.filter(
            tenant=random_tenant,
            data_source_user__code__in=user_codes,
        ).values_list("id", flat=True)

        # 将账号续期至一年前
        new_account_expired_at = datetime.datetime.now() - datetime.timedelta(days=365)

        resp = api_client.put(
            reverse("organization.tenant_user.account_expired_at.batch_update"),
            data={"user_ids": user_ids, "account_expired_at": new_account_expired_at},
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "账号有效期时间不能早于当前时间" in resp.data["message"]


class TestTenantUserStatusBatchUpdateApi:
    """测试批量更新租户用户状态"""

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_batch_enable(self, api_client, random_tenant):
        user_codes = ["zhangsan", "lisi", "wangwu", "liuqi", "lushi", "linshiyi", "baishier"]
        user_ids = TenantUser.objects.filter(
            tenant=random_tenant,
            data_source_user__code__in=user_codes,
        ).values_list("id", flat=True)

        resp = api_client.put(
            reverse("organization.tenant_user.status.batch_update"),
            data={"user_ids": user_ids, "status": TenantUserStatus.ENABLED},
        )
        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert all(
            tenant_user.status == TenantUserStatus.ENABLED
            for tenant_user in TenantUser.objects.filter(id__in=user_ids)
        )

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_batch_disable(self, api_client, random_tenant):
        user_codes = ["zhangsan", "lisi", "wangwu", "liuqi", "lushi", "linshiyi", "baishier"]
        user_ids = TenantUser.objects.filter(
            tenant=random_tenant,
            data_source_user__code__in=user_codes,
        ).values_list("id", flat=True)

        resp = api_client.put(
            reverse("organization.tenant_user.status.batch_update"),
            data={"user_ids": user_ids, "status": TenantUserStatus.DISABLED},
        )
        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert all(
            tenant_user.status == TenantUserStatus.DISABLED
            for tenant_user in TenantUser.objects.filter(id__in=user_ids)
        )

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_status_update_allows_users_from_multiple_data_sources(
        self, api_client, random_tenant, bare_local_data_source, bare_local_data_source_b
    ):
        ds_a = bare_local_data_source
        ds_b = bare_local_data_source_b
        user_a = _create_tenant_user(ds_a, random_tenant, "batch_a", "batch_a", "uid_batch_a")
        user_b = _create_tenant_user(ds_b, random_tenant, "batch_b", "batch_b", "uid_batch_b")

        resp = api_client.put(
            reverse("organization.tenant_user.status.batch_update"),
            data={
                "user_ids": [user_a.id, user_b.id],
                "status": TenantUserStatus.DISABLED,
            },
        )

        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert TenantUser.objects.get(id=user_a.id).status == TenantUserStatus.DISABLED
        assert TenantUser.objects.get(id=user_b.id).status == TenantUserStatus.DISABLED


class TestTenantUserBatchUpdateCustomFieldApi:
    """测试批量更新租户用户指定字段"""

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_batch_update_custom_field(self, api_client, random_tenant, full_local_data_source):
        user_codes = ["zhangsan", "lisi", "wangwu", "liuqi", "lushi", "linshiyi"]
        user_ids = TenantUser.objects.filter(
            tenant=random_tenant,
            data_source_user__code__in=user_codes,
        ).values_list("id", flat=True)

        new_age = 18
        tenant_user_data: Dict[str, Any] = {
            "user_ids": user_ids,
            "field_name": f"{random_tenant.id}_age",
            "value": {
                f"{random_tenant.id}_age": new_age,
            },
        }

        resp = api_client.put(
            reverse(
                "organization.tenant_user.custom_field.batch_update",
                kwargs={"data_source_id": full_local_data_source.id},
            ),
            data=tenant_user_data,
        )
        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert all(
            tenant_user.data_source_user.extras[f"{random_tenant.id}_age"] == new_age
            for tenant_user in TenantUser.objects.filter(id__in=user_ids).select_related("data_source_user")
        )

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_batch_update_custom_field_multiple_enum(self, api_client, random_tenant, full_local_data_source):
        user_codes = ["zhangsan", "lisi", "wangwu", "liuqi", "lushi", "linshiyi"]
        user_ids = TenantUser.objects.filter(
            tenant=random_tenant,
            data_source_user__code__in=user_codes,
        ).values_list("id", flat=True)

        tenant_user_data: Dict[str, Any] = {
            "user_ids": user_ids,
            "field_name": f"{random_tenant.id}_hobbies",
            "value": {
                f"{random_tenant.id}_hobbies": ["gaming", "shopping"],
            },
        }

        resp = api_client.put(
            reverse(
                "organization.tenant_user.custom_field.batch_update",
                kwargs={"data_source_id": full_local_data_source.id},
            ),
            data=tenant_user_data,
        )
        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert all(
            tenant_user.data_source_user.extras[f"{random_tenant.id}_hobbies"] == ["gaming", "shopping"]
            for tenant_user in TenantUser.objects.filter(id__in=user_ids).select_related("data_source_user")
        )

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    @pytest.mark.parametrize(("name", "empty"), [("gender", ""), ("hobbies", [])])
    def test_batch_clear_enum(self, api_client, random_tenant, full_local_data_source, name, empty):
        users = TenantUser.objects.filter(tenant=random_tenant, data_source_user__code__in=["zhangsan", "lisi"])
        field_name = f"{random_tenant.id}_{name}"
        data = {
            "user_ids": list(users.values_list("id", flat=True)),
            "field_name": field_name,
            "value": {field_name: None},
        }
        url = reverse(
            "organization.tenant_user.custom_field.batch_update",
            kwargs={"data_source_id": full_local_data_source.id},
        )
        resp = api_client.put(url, data=data)
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "必须填值" in resp.data["message"]

        TenantUserCustomField.objects.filter(tenant=random_tenant, name=field_name).update(required=False)
        resp = api_client.put(url, data=data)
        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert [u.data_source_user.extras[field_name] for u in users.select_related("data_source_user")] == [
            empty,
            empty,
        ]

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_batch_update_unique_custom_field(self, api_client, random_tenant, full_local_data_source):
        user_codes = ["zhangsan", "lisi"]
        user_ids = TenantUser.objects.filter(
            tenant=random_tenant,
            data_source_user__code__in=user_codes,
        ).values_list("id", flat=True)

        tenant_user_data: Dict[str, Any] = {
            "user_ids": user_ids,
            "field_name": f"{random_tenant.id}_age",
            "value": {
                f"{random_tenant.id}_age": 18,
            },
        }

        TenantUserCustomField.objects.filter(
            tenant=random_tenant,
            name=f"{random_tenant.id}_age",
        ).update(unique=True)

        resp = api_client.put(
            reverse(
                "organization.tenant_user.custom_field.batch_update",
                kwargs={"data_source_id": full_local_data_source.id},
            ),
            data=tenant_user_data,
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "不能在批量操作中修改设置了唯一性的自定义字段" in resp.data["message"]

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_batch_update_required_number_field(self, api_client, random_tenant, full_local_data_source):
        user_ids = list(
            TenantUser.objects.filter(
                tenant=random_tenant, data_source_user__code__in=["zhangsan", "lisi"]
            ).values_list("id", flat=True)
        )
        field_name = f"{random_tenant.id}_age"
        TenantUserCustomField.objects.filter(tenant=random_tenant, name=field_name).update(required=True, unique=False)
        url = reverse(
            "organization.tenant_user.custom_field.batch_update",
            kwargs={"data_source_id": full_local_data_source.id},
        )

        resp = api_client.put(url, data={"user_ids": user_ids, "field_name": field_name, "value": {field_name: ""}})
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "必须填值" in resp.data["message"]

        resp = api_client.put(url, data={"user_ids": user_ids, "field_name": field_name, "value": {field_name: 0}})
        assert resp.status_code == status.HTTP_204_NO_CONTENT

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_batch_update_uneditable_custom_field(self, api_client, random_tenant, full_local_data_source):
        user_codes = ["zhangsan", "lisi"]
        user_ids = TenantUser.objects.filter(
            tenant=random_tenant,
            data_source_user__code__in=user_codes,
        ).values_list("id", flat=True)

        tenant_user_data: Dict[str, Any] = {
            "user_ids": user_ids,
            "field_name": f"{random_tenant.id}_age",
            "value": {
                f"{random_tenant.id}_age": 18,
            },
        }

        TenantUserCustomField.objects.filter(
            tenant=random_tenant,
            name=f"{random_tenant.id}_age",
        ).update(manager_editable=False)

        resp = api_client.put(
            reverse(
                "organization.tenant_user.custom_field.batch_update",
                kwargs={"data_source_id": full_local_data_source.id},
            ),
            data=tenant_user_data,
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "当前租户不存在管理员可编辑的自定义字段" in resp.data["message"]

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_batch_update_multiple_custom_fields(self, api_client, random_tenant, full_local_data_source):
        user_codes = ["zhangsan", "lisi"]
        user_ids = TenantUser.objects.filter(
            tenant=random_tenant,
            data_source_user__code__in=user_codes,
        ).values_list("id", flat=True)

        tenant_user_data: Dict[str, Any] = {
            "user_ids": user_ids,
            "field_name": f"{random_tenant.id}_age",
            "value": {
                f"{random_tenant.id}_age": 18,
                f"{random_tenant.id}_gender": "male",
            },
        }

        TenantUserCustomField.objects.filter(
            tenant=random_tenant,
            name=f"{random_tenant.id}_age",
        ).update(manager_editable=False)

        resp = api_client.put(
            reverse(
                "organization.tenant_user.custom_field.batch_update",
                kwargs={"data_source_id": full_local_data_source.id},
            ),
            data=tenant_user_data,
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "一次只能批量更新一个自定义字段" in resp.data["message"]

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_custom_field_update_rejects_users_from_another_data_source(
        self,
        api_client,
        random_tenant,
        bare_local_data_source,
        bare_local_data_source_b,
        random_tenant_custom_fields,
    ):
        ds_a = bare_local_data_source
        ds_b = bare_local_data_source_b
        user_a = _create_tenant_user(ds_a, random_tenant, "cf_a", "cf_a", "uid_cf_a")
        user_b = _create_tenant_user(ds_b, random_tenant, "cf_b", "cf_b", "uid_cf_b")
        age_field = random_tenant_custom_fields[0]

        resp = api_client.put(
            reverse("organization.tenant_user.custom_field.batch_update", kwargs={"data_source_id": ds_a.id}),
            data={
                "user_ids": [user_a.id, user_b.id],
                "field_name": age_field.name,
                "value": {age_field.name: 18},
            },
        )

        assert resp.status_code == status.HTTP_400_BAD_REQUEST


class TestTenantUserBatchUpdateLeaderApi:
    """测试批量更新租户用户 - 上级关系"""

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_batch_update_valid_leader(self, api_client, random_tenant, full_local_data_source):
        user_codes = ["zhangsan", "lisi", "wangwu", "liuqi", "lushi", "linshiyi"]

        tenant_users = TenantUser.objects.filter(
            tenant=random_tenant,
            data_source_user__code__in=user_codes,
        )
        user_ids = tenant_users.values_list("id", flat=True)
        data_source_user_ids = tenant_users.values_list("data_source_user_id", flat=True)

        # 用户列表中前两个作为上级，其余作为下属
        tenant_user_data: Dict[str, Any] = {
            "user_ids": user_ids[2:],
            "leader_ids": user_ids[:2],
        }

        resp = api_client.put(
            reverse(
                "organization.tenant_user.leader.batch_update",
                kwargs={"data_source_id": full_local_data_source.id},
            ),
            data=tenant_user_data,
        )

        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert all(
            DataSourceUserLeaderRelation.objects.filter(user_id=user_id, leader_id=leader_id).exists()
            for leader_id, user_id in itertools.product(data_source_user_ids[:2], data_source_user_ids[2:])
        )

    @pytest.mark.usefixtures("_init_tenant_users_depts")
    def test_batch_update_invalid_leader(self, api_client, random_tenant, full_local_data_source):
        user_codes = ["zhangsan", "lisi", "wangwu", "liuqi", "lushi", "linshiyi"]
        user_ids = TenantUser.objects.filter(
            tenant=random_tenant,
            data_source_user__code__in=user_codes,
        ).values_list("id", flat=True)

        # 将用户列表中的前两个作为上级
        tenant_user_data: Dict[str, Any] = {
            "user_ids": user_ids,
            "leader_ids": user_ids[:2],
        }

        resp = api_client.put(
            reverse(
                "organization.tenant_user.leader.batch_update",
                kwargs={"data_source_id": full_local_data_source.id},
            ),
            data=tenant_user_data,
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "不能设置为自己的直属上级" in resp.data["message"]
