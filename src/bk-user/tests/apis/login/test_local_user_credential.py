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
from bkuser.apis.login.serializers import LocalUserCredentialAuthenticateInputSLZ
from bkuser.apps.data_source.constants import DataSourceUsernameGenerateRule
from bkuser.apps.data_source.models import (
    DataSource,
    DataSourceUser,
    DataSourceUsernameGenerateConfig,
    LocalDataSourceIdentityInfo,
)
from bkuser.apps.tenant.constants import TenantUserIdRuleEnum
from bkuser.apps.tenant.models import TenantUserIDGenerateConfig
from bkuser.common.hashers import make_password
from django.urls import reverse
from rest_framework import status

pytestmark = pytest.mark.django_db

PASSWORD = "Passw0rd!2024"


@pytest.fixture
def legacy_data_source(random_tenant, bare_local_data_source) -> DataSource:
    """2.x 迁移的数据源：bk_username 为 `原始用户名@ldap.corp`，用户名后缀为 `_ldap.corp`"""
    DataSourceUsernameGenerateConfig.objects.create(
        data_source=bare_local_data_source, rule=DataSourceUsernameGenerateRule.ADD_AFFIX, suffix="_ldap.corp"
    )
    TenantUserIDGenerateConfig.objects.create(
        data_source=bare_local_data_source,
        target_tenant=random_tenant,
        rule=TenantUserIdRuleEnum.RAW_USERNAME_WITH_DOMAIN,
        domain="ldap.corp",
    )
    user = DataSourceUser.objects.create(
        data_source=bare_local_data_source, code="zhangsan", username="zhangsan_ldap.corp", full_name="张三"
    )
    LocalDataSourceIdentityInfo.objects.create(
        user=user, data_source=bare_local_data_source, username=user.username, password=make_password(PASSWORD)
    )
    return bare_local_data_source


def test_normalize_legacy_login_name(legacy_data_source, bare_local_data_source_b):
    slz = LocalUserCredentialAuthenticateInputSLZ(
        data={
            "data_source_ids": [bare_local_data_source_b.id, legacy_data_source.id],
            "username": "zhangsan@ldap.corp",
            "password": PASSWORD,
        }
    )
    slz.is_valid(raise_exception=True)
    assert slz.validated_data["data_source_ids"] == [legacy_data_source.id]
    assert slz.validated_data["username"] == "zhangsan_ldap.corp"


def test_plain_login_name_keeps_data_sources(django_assert_num_queries):
    data = {"data_source_ids": [1, 2], "username": "zhangsan", "password": PASSWORD}
    slz = LocalUserCredentialAuthenticateInputSLZ(data=data)
    with django_assert_num_queries(0):
        slz.is_valid(raise_exception=True)
    assert slz.validated_data == data


@pytest.mark.parametrize("username", ["zhangsan@unknown.corp", "zhangsan@other@ldap.corp", "-zhangsan@ldap.corp"])
def test_validate_resolved_username(legacy_data_source, username):
    slz = LocalUserCredentialAuthenticateInputSLZ(
        data={"data_source_ids": [legacy_data_source.id], "username": username, "password": PASSWORD}
    )
    assert not slz.is_valid()
    assert "username" in slz.errors


@pytest.mark.parametrize("username", ["zhangsan@ldap.corp", "zhangsan_ldap.corp"])
def test_authenticate_legacy_login_name(api_client, legacy_data_source, username):
    resp = api_client.post(
        reverse("login.local_user_credentials.authenticate"),
        data={"data_source_ids": [legacy_data_source.id], "username": username, "password": PASSWORD},
        format="json",
    )

    assert resp.status_code == status.HTTP_200_OK
    assert [u["username"] for u in resp.data] == ["zhangsan_ldap.corp"]


@pytest.mark.parametrize(
    ("username", "password"),
    [
        ("zhangsan@ldap.corp", "wrong-password"),
        ("zhangsan@unknown.corp", PASSWORD),
        ("zhangsan@", PASSWORD),
        ("@ldap.corp", PASSWORD),
        ("zhangsan@ldap@corp", PASSWORD),
        # 原始用户名不符合用户名规则
        ("-zhangsan@ldap.corp", PASSWORD),
    ],
)
def test_authenticate_failed(api_client, legacy_data_source, username, password):
    resp = api_client.post(
        reverse("login.local_user_credentials.authenticate"),
        data={"data_source_ids": [legacy_data_source.id], "username": username, "password": password},
        format="json",
    )

    assert resp.status_code == status.HTTP_400_BAD_REQUEST
