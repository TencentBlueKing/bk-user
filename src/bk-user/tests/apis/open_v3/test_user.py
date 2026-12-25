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
import pytest
from bkuser.apps.data_source.constants import DataSourceTypeEnum
from bkuser.apps.data_source.models import DataSource, DataSourceUser
from bkuser.apps.tenant.constants import TenantUserStatus
from bkuser.apps.tenant.models import TenantDepartment, TenantUser
from bkuser.biz.virtual_user import VirtualUserHandler
from bkuser.plugins.constants import DataSourcePluginEnum
from bkuser.plugins.local.models import LocalDataSourcePluginConfig
from django.conf import settings
from django.urls import reverse
from rest_framework import status

from tests.test_utils.helpers import generate_random_string
from tests.test_utils.tenant import create_tenant

pytestmark = pytest.mark.django_db


@pytest.mark.usefixtures("_init_tenant_users_depts")
class TestTenantUserDisplayInfoListApi:
    def test_standard(self, api_client):
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        lisi = TenantUser.objects.get(data_source_user__username="lisi")
        resp = api_client.get(
            reverse("open_v3.tenant_user.display_info.list"), data={"bk_usernames": ",".join([zhangsan.id, lisi.id])}
        )

        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 2
        assert {t["bk_username"] for t in resp.data} == {zhangsan.id, lisi.id}
        assert {t["display_name"] for t in resp.data} == {"zhangsan(张三)", "lisi(李四)"}

    def test_with_invalid_bk_usernames(self, api_client):
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        resp = api_client.get(
            reverse("open_v3.tenant_user.display_info.list"), data={"bk_usernames": ",".join([zhangsan.id, "invalid"])}
        )

        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 1
        assert resp.data[0]["bk_username"] == zhangsan.id
        assert resp.data[0]["display_name"] == "zhangsan(张三)"

    def test_with_no_bk_usernames(self, api_client):
        resp = api_client.get(reverse("open_v3.tenant_user.display_info.list"), data={"bk_usernames": ""})
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_with_invalid_length(self, api_client):
        resp = api_client.get(
            reverse("open_v3.tenant_user.display_info.list"),
            data={
                "bk_usernames": ",".join(
                    map(str, range(1, settings.BATCH_QUERY_USER_DISPLAY_INFO_BY_BK_USERNAME_LIMIT + 2))
                )
            },
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.usefixtures("_init_tenant_users_depts")
class TestTenantUserRetrieveApi:
    def test_standard(self, api_client, random_tenant):
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        resp = api_client.get(reverse("open_v3.tenant_user.retrieve", kwargs={"id": zhangsan.id}))
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["bk_username"] == zhangsan.id
        assert resp.data["display_name"] == "zhangsan(张三)"
        assert resp.data["language"] == "zh-cn"
        assert resp.data["time_zone"] == "Asia/Shanghai"
        assert resp.data["status"] == TenantUserStatus.ENABLED
        assert resp.data["tenant_id"] == random_tenant.id

    def test_tenant_not_found(self, api_client):
        resp = api_client.get(reverse("open_v3.tenant_user.retrieve", kwargs={"id": "not_exist"}))
        assert resp.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.usefixtures("_init_tenant_users_depts")
class TestTenantUserDepartmentListApi:
    def test_with_not_ancestors(self, api_client):
        # with_ancestors = False
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        company = TenantDepartment.objects.get(data_source_department__name="公司")
        resp = api_client.get(reverse("open_v3.tenant_user.department.list", kwargs={"id": zhangsan.id}))
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data[0]["id"] == company.id
        assert resp.data[0]["name"] == "公司"
        assert "ancestors" not in resp.data[0]

    def test_with_no_ancestors(self, api_client):
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        company = TenantDepartment.objects.get(data_source_department__name="公司")
        resp = api_client.get(
            reverse("open_v3.tenant_user.department.list", kwargs={"id": zhangsan.id}), data={"with_ancestors": True}
        )
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data[0]["id"] == company.id
        assert resp.data[0]["name"] == "公司"
        assert resp.data[0]["ancestors"] == []

    def test_with_ancestors(self, api_client):
        lisi = TenantUser.objects.get(data_source_user__username="lisi")
        company = TenantDepartment.objects.get(data_source_department__name="公司")
        dept_a = TenantDepartment.objects.get(data_source_department__name="部门A")
        dept_aa = TenantDepartment.objects.get(data_source_department__name="中心AA")
        resp = api_client.get(
            reverse("open_v3.tenant_user.department.list", kwargs={"id": lisi.id}), data={"with_ancestors": True}
        )
        assert resp.status_code == status.HTTP_200_OK
        assert {d["id"] for d in resp.data} == {dept_a.id, dept_aa.id}
        assert {d["name"] for d in resp.data} == {"部门A", "中心AA"}
        assert resp.data[0]["ancestors"] == [{"id": company.id, "name": "公司"}]
        assert resp.data[1]["ancestors"] == [{"id": company.id, "name": "公司"}, {"id": dept_a.id, "name": "部门A"}]

    def test_with_invalid_user(self, api_client):
        resp = api_client.get(reverse("open_v3.tenant_user.department.list", kwargs={"id": "a1e5b2f6c3g7d4h8"}))
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_with_no_department(self, api_client):
        freedom = TenantUser.objects.get(data_source_user__username="freedom")
        resp = api_client.get(
            reverse("open_v3.tenant_user.department.list", kwargs={"id": freedom.id}), data={"with_ancestors": True}
        )
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 0


@pytest.mark.usefixtures("_init_tenant_users_depts")
class TestTenantUserLeaderListApi:
    def test_with_single_leader(self, api_client):
        lisi = TenantUser.objects.get(data_source_user__username="lisi")
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        resp = api_client.get(reverse("open_v3.tenant_user.leader.list", kwargs={"id": lisi.id}))
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data[0]["bk_username"] == zhangsan.id
        assert resp.data[0]["display_name"] == "zhangsan(张三)"

    def test_with_multiple_leader(self, api_client):
        lisi = TenantUser.objects.get(data_source_user__username="lisi")
        wangwu = TenantUser.objects.get(data_source_user__username="wangwu")
        maiba = TenantUser.objects.get(data_source_user__username="maiba")
        resp = api_client.get(reverse("open_v3.tenant_user.leader.list", kwargs={"id": maiba.id}))
        assert resp.status_code == status.HTTP_200_OK
        assert {t["bk_username"] for t in resp.data} == {wangwu.id, lisi.id}
        assert {t["display_name"] for t in resp.data} == {"lisi(李四)", "wangwu(王五)"}

    def test_with_no_leader(self, api_client):
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        resp = api_client.get(reverse("open_v3.tenant_user.leader.list", kwargs={"id": zhangsan.id}))
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 0

    def test_with_invalid_user(self, api_client):
        resp = api_client.get(reverse("open_v3.tenant_user.leader.list", kwargs={"id": "a1e5b2f6c3g7d4h8"}))
        assert resp.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.usefixtures("_init_tenant_users_depts")
class TestTenantUserVirtualUserListApi:
    def test_with_owned_virtual_users_and_multiple_statuses(self, api_client, bare_virtual_data_source):
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        lisi = TenantUser.objects.get(data_source_user__username="lisi")

        v_enabled = VirtualUserHandler.create(bare_virtual_data_source, "v_enabled", "启用机器人")
        v_disabled = VirtualUserHandler.create(bare_virtual_data_source, "v_disabled", "禁用机器人")
        v_disabled.status = TenantUserStatus.DISABLED
        v_disabled.save(update_fields=["status"])

        v_expired = VirtualUserHandler.create(bare_virtual_data_source, "v_expired", "过期机器人")
        v_expired.status = TenantUserStatus.EXPIRED
        v_expired.save(update_fields=["status"])

        # 属于其他责任人的虚拟用户，不应出现在结果中
        v_other = VirtualUserHandler.create(bare_virtual_data_source, "v_other", "其他机器人")

        VirtualUserHandler.add_owners(v_enabled, [zhangsan.id])
        VirtualUserHandler.add_owners(v_disabled, [zhangsan.id])
        VirtualUserHandler.add_owners(v_expired, [zhangsan.id])
        VirtualUserHandler.add_owners(v_other, [lisi.id])

        resp = api_client.get(reverse("open_v3.tenant_user.virtual_user.list", kwargs={"id": zhangsan.id}))
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 3

        # 按 bk_username (id) 升序排列
        expected_ids = sorted([v_enabled.id, v_disabled.id, v_expired.id])
        assert [item["bk_username"] for item in resp.data] == expected_ids

        item_map = {item["bk_username"]: item for item in resp.data}
        assert item_map[v_enabled.id] == {
            "bk_username": v_enabled.id,
            "login_name": "v_enabled",
            "full_name": "启用机器人",
            "display_name": "v_enabled(启用机器人)",
            "status": TenantUserStatus.ENABLED,
        }
        assert item_map[v_disabled.id]["status"] == TenantUserStatus.DISABLED
        assert item_map[v_expired.id]["status"] == TenantUserStatus.EXPIRED

    def test_with_collaborated_real_user(self, api_client, random_tenant, bare_virtual_data_source):
        # 构造协同来源租户的 REAL 数据源，并将其用户同步到当前租户
        source_tenant = create_tenant(generate_random_string())
        collab_ds = DataSource.objects.create(
            owner_tenant_id=source_tenant.id,
            type=DataSourceTypeEnum.REAL,
            name=generate_random_string(),
            plugin_id=DataSourcePluginEnum.LOCAL,
            plugin_config=LocalDataSourcePluginConfig(enable_password=False),
        )
        collab_ds_user = DataSourceUser.objects.create(
            data_source=collab_ds,
            code="collab_user",
            username="collab_user",
            full_name="协同用户",
        )
        collab_tenant_user = TenantUser.objects.create(
            id=generate_random_string(),
            tenant=random_tenant,
            data_source=collab_ds,
            data_source_user=collab_ds_user,
        )

        v_user = VirtualUserHandler.create(bare_virtual_data_source, "v_collab", "协同虚拟账号")
        VirtualUserHandler.add_owners(v_user, [collab_tenant_user.id])

        resp = api_client.get(reverse("open_v3.tenant_user.virtual_user.list", kwargs={"id": collab_tenant_user.id}))
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data == [
            {
                "bk_username": v_user.id,
                "login_name": "v_collab",
                "full_name": "协同虚拟账号",
                "display_name": "v_collab(协同虚拟账号)",
                "status": TenantUserStatus.ENABLED,
            }
        ]

    def test_with_no_owned_virtual_user(self, api_client, bare_virtual_data_source):
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        resp = api_client.get(reverse("open_v3.tenant_user.virtual_user.list", kwargs={"id": zhangsan.id}))
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data == []

    def test_with_non_existent_user(self, api_client):
        resp = api_client.get(reverse("open_v3.tenant_user.virtual_user.list", kwargs={"id": "not_exist_user"}))
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_with_virtual_user_id_returns_404(self, api_client, bare_virtual_data_source):
        v_user = VirtualUserHandler.create(bare_virtual_data_source, "v_robot", "机器人")
        resp = api_client.get(reverse("open_v3.tenant_user.virtual_user.list", kwargs={"id": v_user.id}))
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_with_builtin_management_user_returns_404(self, api_client, random_tenant):
        builtin_ds = DataSource.objects.get(
            owner_tenant_id=random_tenant.id, type=DataSourceTypeEnum.BUILTIN_MANAGEMENT
        )
        builtin_ds_user = DataSourceUser.objects.create(
            data_source=builtin_ds,
            code="admin",
            username="admin",
            full_name="admin",
        )
        builtin_tenant_user = TenantUser.objects.create(
            id=generate_random_string(),
            tenant=random_tenant,
            data_source=builtin_ds,
            data_source_user=builtin_ds_user,
        )
        resp = api_client.get(reverse("open_v3.tenant_user.virtual_user.list", kwargs={"id": builtin_tenant_user.id}))
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_with_other_tenant_user_returns_404(self, api_client):
        other_tenant = create_tenant(generate_random_string())
        other_ds = DataSource.objects.create(
            owner_tenant_id=other_tenant.id,
            type=DataSourceTypeEnum.REAL,
            name=generate_random_string(),
            plugin_id=DataSourcePluginEnum.LOCAL,
            plugin_config=LocalDataSourcePluginConfig(enable_password=False),
        )
        other_ds_user = DataSourceUser.objects.create(
            data_source=other_ds,
            code="other_user",
            username="other_user",
            full_name="跨租户用户",
        )
        other_tenant_user = TenantUser.objects.create(
            id=generate_random_string(),
            tenant=other_tenant,
            data_source=other_ds,
            data_source_user=other_ds_user,
        )
        resp = api_client.get(reverse("open_v3.tenant_user.virtual_user.list", kwargs={"id": other_tenant_user.id}))
        assert resp.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.usefixtures("_init_tenant_users_depts")
class TestTenantUserListApi:
    def test_standard(self, api_client):
        resp = api_client.get(reverse("open_v3.tenant_user.list"), data={"page": 1, "page_size": 11})
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["count"] == 11
        assert len(resp.data["results"]) == 11
        assert all("bk_username" in t for t in resp.data["results"])
        assert {t["status"] for t in resp.data["results"]} == {TenantUserStatus.ENABLED}
        assert {t["full_name"] for t in resp.data["results"]} == {
            "张三",
            "李四",
            "王五",
            "赵六",
            "柳七",
            "麦八",
            "杨九",
            "鲁十",
            "林十一",
            "白十二",
            "自由人",
        }
        assert {t["display_name"] for t in resp.data["results"]} == {
            "zhangsan(张三)",
            "lisi(李四)",
            "wangwu(王五)",
            "zhaoliu(赵六)",
            "liuqi(柳七)",
            "maiba(麦八)",
            "yangjiu(杨九)",
            "lushi(鲁十)",
            "linshiyi(林十一)",
            "baishier(白十二)",
            "freedom(自由人)",
        }


@pytest.mark.usefixtures("_init_tenant_users_depts")
class TestTenantUserSensitiveInfoListApi:
    def test_list_tenant_user(self, api_client):
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        lisi = TenantUser.objects.get(data_source_user__username="lisi")
        resp = api_client.get(
            reverse("open_v3.tenant_user.sensitive_info.list"), data={"bk_usernames": ",".join([zhangsan.id, lisi.id])}
        )

        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 2
        assert {t["bk_username"] for t in resp.data} == {zhangsan.id, lisi.id}
        assert {t["phone"] for t in resp.data} == {"13512345671", "13512345672"}
        assert {t["email"] for t in resp.data} == {"zhangsan@m.com", "lisi@m.com"}
        assert {t["phone_country_code"] for t in resp.data} == {"86"}
        assert all("wx_userid" in t for t in resp.data)

    def test_with_invalid_bk_usernames(self, api_client):
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        resp = api_client.get(
            reverse("open_v3.tenant_user.sensitive_info.list"),
            data={"bk_usernames": ",".join([zhangsan.id, "invalid"])},
        )

        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 1
        assert resp.data[0]["bk_username"] == zhangsan.id
        assert resp.data[0]["phone"] == "13512345671"
        assert resp.data[0]["email"] == "zhangsan@m.com"
        assert resp.data[0]["phone_country_code"] == "86"
        assert all("wx_userid" in t for t in resp.data)

    def test_with_no_bk_usernames(self, api_client):
        resp = api_client.get(reverse("open_v3.tenant_user.sensitive_info.list"), data={"bk_usernames": ""})
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_with_invalid_length(self, api_client):
        resp = api_client.get(
            reverse("open_v3.tenant_user.sensitive_info.list"),
            data={"bk_usernames": ",".join(map(str, range(1, 102)))},
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.usefixtures("_init_tenant_users_depts")
class TestTenantUserContactProfileListApi:
    def test_list_tenant_user(self, api_client):
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        lisi = TenantUser.objects.get(data_source_user__username="lisi")
        resp = api_client.get(
            reverse("open_v3.tenant_user.contact_profile.list"),
            data={"bk_usernames": ",".join([zhangsan.id, lisi.id])},
        )

        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 2
        assert {t["bk_username"] for t in resp.data} == {zhangsan.id, lisi.id}
        assert {t["login_name"] for t in resp.data} == {"zhangsan", "lisi"}
        assert {t["phone"] for t in resp.data} == {"13512345671", "13512345672"}
        assert {t["email"] for t in resp.data} == {"zhangsan@m.com", "lisi@m.com"}
        assert {t["phone_country_code"] for t in resp.data} == {"86"}
        assert all("wx_userid" in t for t in resp.data)
        assert all("data_source_id" in t for t in resp.data)

    def test_with_invalid_bk_usernames(self, api_client):
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        resp = api_client.get(
            reverse("open_v3.tenant_user.contact_profile.list"),
            data={"bk_usernames": ",".join([zhangsan.id, "invalid"])},
        )

        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 1
        assert resp.data[0]["bk_username"] == zhangsan.id
        assert resp.data[0]["login_name"] == "zhangsan"
        assert resp.data[0]["phone"] == "13512345671"
        assert resp.data[0]["email"] == "zhangsan@m.com"
        assert resp.data[0]["phone_country_code"] == "86"
        assert all("wx_userid" in t for t in resp.data)
        assert resp.data[0]["data_source_id"] == zhangsan.data_source_id

    def test_with_no_bk_usernames(self, api_client):
        resp = api_client.get(reverse("open_v3.tenant_user.contact_profile.list"), data={"bk_usernames": ""})
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_with_invalid_length(self, api_client):
        resp = api_client.get(
            reverse("open_v3.tenant_user.contact_profile.list"),
            data={"bk_usernames": ",".join(map(str, range(1, 102)))},
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST


@pytest.mark.usefixtures("_init_tenant_users_depts")
class TestTenantUserLookupApi:
    def test_with_login_names(self, api_client, random_tenant):
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        lisi = TenantUser.objects.get(data_source_user__username="lisi")
        resp = api_client.get(
            reverse("open_v3.tenant_user.lookup"), data={"lookups": "zhangsan,lisi", "lookup_field": "login_name"}
        )
        assert resp.status_code == status.HTTP_200_OK
        assert {t["bk_username"] for t in resp.data} == {zhangsan.id, lisi.id}
        assert {t["display_name"] for t in resp.data} == {"zhangsan(张三)", "lisi(李四)"}
        assert {t["login_name"] for t in resp.data} == {"zhangsan", "lisi"}

    def test_with_bk_usernames(self, api_client, random_tenant):
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        lisi = TenantUser.objects.get(data_source_user__username="lisi")
        resp = api_client.get(
            reverse("open_v3.tenant_user.lookup"),
            data={"lookups": ",".join([zhangsan.id, lisi.id]), "lookup_field": "bk_username"},
        )
        assert resp.status_code == status.HTTP_200_OK
        assert {t["bk_username"] for t in resp.data} == {zhangsan.id, lisi.id}
        assert {t["display_name"] for t in resp.data} == {"zhangsan(张三)", "lisi(李四)"}
        assert {t["login_name"] for t in resp.data} == {"zhangsan", "lisi"}

    def test_with_no_match(self, api_client, random_tenant):
        resp = api_client.get(
            reverse("open_v3.tenant_user.lookup"), data={"lookups": "not_exist", "lookup_field": "login_name"}
        )
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 0

    def test_with_max_item_length_exceeded(self, api_client, random_tenant):
        resp = api_client.get(
            reverse("open_v3.tenant_user.lookup"),
            data={"lookups": "a" * 65, "lookup_field": "login_name"},
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "每个对象长度不能超过 64 个字符." in resp.data["message"]


@pytest.mark.usefixtures("_init_virtual_tenant_users")
class TestVirtualUserLookupApi:
    def test_with_login_names(self, api_client, random_tenant):
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        lisi = TenantUser.objects.get(data_source_user__username="lisi")
        resp = api_client.get(
            reverse("open_v3.virtual_user.lookup"), data={"lookups": "zhangsan,lisi", "lookup_field": "login_name"}
        )
        assert resp.status_code == status.HTTP_200_OK
        assert {t["bk_username"] for t in resp.data} == {zhangsan.id, lisi.id}
        assert {t["display_name"] for t in resp.data} == {"zhangsan(张三)", "lisi(李四)"}
        assert {t["login_name"] for t in resp.data} == {"zhangsan", "lisi"}

    def test_with_bk_usernames(self, api_client, random_tenant):
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        lisi = TenantUser.objects.get(data_source_user__username="lisi")
        resp = api_client.get(
            reverse("open_v3.virtual_user.lookup"),
            data={"lookups": ",".join([zhangsan.id, lisi.id]), "lookup_field": "bk_username"},
        )
        assert resp.status_code == status.HTTP_200_OK
        assert {t["bk_username"] for t in resp.data} == {zhangsan.id, lisi.id}
        assert {t["display_name"] for t in resp.data} == {"zhangsan(张三)", "lisi(李四)"}
        assert {t["login_name"] for t in resp.data} == {"zhangsan", "lisi"}

    def test_with_not_match(self, api_client, random_tenant):
        resp = api_client.get(
            reverse("open_v3.virtual_user.lookup"), data={"lookups": "not_exist", "lookup_field": "login_name"}
        )
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 0


@pytest.mark.usefixtures("_init_virtual_tenant_users")
class TestVirtualUserListApi:
    def test_standard(self, api_client):
        zhangsan = TenantUser.objects.get(data_source_user__username="zhangsan")
        lisi = TenantUser.objects.get(data_source_user__username="lisi")
        resp = api_client.get(reverse("open_v3.virtual_user.list"), data={"page": 1, "page_size": 10})
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["count"] == 2
        assert len(resp.data["results"]) == 2
        assert {t["bk_username"] for t in resp.data["results"]} == {zhangsan.id, lisi.id}
        assert {t["display_name"] for t in resp.data["results"]} == {"zhangsan(张三)", "lisi(李四)"}
        assert {t["login_name"] for t in resp.data["results"]} == {"zhangsan", "lisi"}
        assert {t["full_name"] for t in resp.data["results"]} == {"张三", "李四"}
        assert {t["status"] for t in resp.data["results"]} == {TenantUserStatus.ENABLED}
