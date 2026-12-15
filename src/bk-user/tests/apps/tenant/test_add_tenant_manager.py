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

from io import StringIO

import pytest
from bkuser.apps.data_source.constants import DataSourceTypeEnum
from bkuser.apps.data_source.models import DataSource, DataSourceUser
from bkuser.apps.tenant.models import Tenant, TenantManager, TenantUser
from bkuser.plugins.constants import DataSourcePluginEnum
from bkuser.plugins.local.models import LocalDataSourcePluginConfig
from django.core.management import CommandError, call_command
from django.test import override_settings

from tests.test_utils.helpers import generate_random_string

pytestmark = pytest.mark.django_db


def _call(**options) -> str:
    out = StringIO()
    call_command("add_tenant_manager", stdout=out, stderr=StringIO(), **options)
    return out.getvalue()


def _create_user(
    tenant: Tenant,
    username: str,
    ds_type: DataSourceTypeEnum = DataSourceTypeEnum.REAL,
    owner_tenant: Tenant | None = None,
) -> TenantUser:
    owner = owner_tenant or tenant
    ds, _ = DataSource.objects.get_or_create(
        owner_tenant_id=owner.id,
        type=ds_type,
        defaults={
            "name": generate_random_string(),
            "plugin_id": DataSourcePluginEnum.LOCAL,
            "plugin_config": LocalDataSourcePluginConfig(enable_password=False),
        },
    )
    ds_user = DataSourceUser.objects.create(data_source=ds, code=username, username=username, full_name=username)
    return TenantUser.objects.create(
        id=generate_random_string(), tenant=tenant, data_source=ds, data_source_user=ds_user
    )


@override_settings(ENABLE_MULTI_TENANT_MODE=False)
def test_single_tenant_mode_adds_default_tenant_manager(default_tenant):
    user = _create_user(default_tenant, "alice")

    output = _call(username="alice")

    assert "successfully" in output
    assert TenantManager.objects.filter(tenant=default_tenant, tenant_user=user).exists()


@override_settings(ENABLE_MULTI_TENANT_MODE=False)
def test_single_tenant_mode_ignores_tenant_id(default_tenant, random_tenant):
    default_user = _create_user(default_tenant, "alice")
    other_user = _create_user(random_tenant, "alice")

    _call(tenant_id=random_tenant.id, username="alice")

    assert TenantManager.objects.filter(tenant=default_tenant, tenant_user=default_user).exists()
    assert not TenantManager.objects.filter(tenant=random_tenant, tenant_user=other_user).exists()


@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_multi_tenant_mode_requires_tenant_id(default_tenant):
    with pytest.raises(CommandError, match="tenant_id is required"):
        _call(username="alice")


@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_multi_tenant_mode_adds_specified_tenant_manager(default_tenant, random_tenant):
    user = _create_user(random_tenant, "alice")

    output = _call(tenant_id=random_tenant.id, username="alice")

    assert "successfully" in output
    assert TenantManager.objects.filter(tenant=random_tenant, tenant_user=user).exists()
    assert not TenantManager.objects.filter(tenant=default_tenant).exists()


def test_rejects_empty_username(default_tenant):
    with pytest.raises(CommandError, match="username is required"):
        _call(username="")


@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_rejects_not_exists_tenant():
    with pytest.raises(CommandError, match="does not exist"):
        _call(tenant_id="not-exists", username="alice")


def test_rejects_non_own_real_users(default_tenant, random_tenant):
    _create_user(default_tenant, "virtual_user", ds_type=DataSourceTypeEnum.VIRTUAL)
    _create_user(default_tenant, "builtin_user", ds_type=DataSourceTypeEnum.BUILTIN_MANAGEMENT)
    _create_user(default_tenant, "collab_user", owner_tenant=random_tenant)
    _create_user(random_tenant, "other_tenant_user")

    for username in ("missing_user", "virtual_user", "builtin_user", "collab_user", "other_tenant_user"):
        with pytest.raises(CommandError, match="does not exist"):
            _call(username=username)

    assert not TenantManager.objects.filter(tenant=default_tenant).exists()


def test_skips_when_already_manager(default_tenant):
    user = _create_user(default_tenant, "alice")
    _call(username="alice")

    output = _call(username="alice")

    assert "skip" in output
    assert TenantManager.objects.filter(tenant=default_tenant, tenant_user=user).count() == 1
