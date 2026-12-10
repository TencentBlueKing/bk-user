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


def _call(**options) -> tuple[str, str]:
    out = StringIO()
    err = StringIO()
    call_command("add_tenant_manager", stdout=out, stderr=err, **options)
    return out.getvalue(), err.getvalue()


def _create_data_source(
    owner_tenant: Tenant,
    ds_type: DataSourceTypeEnum = DataSourceTypeEnum.REAL,
) -> DataSource:
    return DataSource.objects.create(
        name=generate_random_string(),
        owner_tenant_id=owner_tenant.id,
        type=ds_type,
        plugin_id=DataSourcePluginEnum.LOCAL,
        plugin_config=LocalDataSourcePluginConfig(enable_password=False),
    )


def _create_tenant_user(tenant: Tenant, data_source: DataSource, username: str) -> TenantUser:
    ds_user = DataSourceUser.objects.create(
        data_source=data_source,
        code=f"{username}-{generate_random_string(6)}",
        username=username,
        full_name=username,
    )
    return TenantUser.objects.create(
        id=generate_random_string(),
        tenant=tenant,
        data_source=data_source,
        data_source_user=ds_user,
    )


@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_multi_tenant_mode_adds_real_user_as_manager(random_tenant):
    real_ds = _create_data_source(random_tenant, DataSourceTypeEnum.REAL)
    tenant_user = _create_tenant_user(random_tenant, real_ds, "alice")

    out, err = _call(tenant_id=random_tenant.id, username="alice")

    assert err == ""
    assert "successfully" in out
    assert "alice" in out
    assert tenant_user.id in out
    assert random_tenant.id in out
    assert TenantManager.objects.filter(tenant=random_tenant, tenant_user=tenant_user).exists()


@override_settings(ENABLE_MULTI_TENANT_MODE=False)
def test_single_tenant_mode_adds_default_tenant_real_user(default_tenant):
    real_ds = _create_data_source(default_tenant, DataSourceTypeEnum.REAL)
    tenant_user = _create_tenant_user(default_tenant, real_ds, "alice")

    out, err = _call(username="alice")

    assert err == ""
    assert "successfully" in out
    assert TenantManager.objects.filter(tenant=default_tenant, tenant_user=tenant_user).exists()


@override_settings(ENABLE_MULTI_TENANT_MODE=False)
def test_single_tenant_mode_ignores_other_tenant_id(default_tenant, random_tenant):
    default_ds = _create_data_source(default_tenant, DataSourceTypeEnum.REAL)
    default_user = _create_tenant_user(default_tenant, default_ds, "alice")

    other_ds = _create_data_source(random_tenant, DataSourceTypeEnum.REAL)
    other_user = _create_tenant_user(random_tenant, other_ds, "alice")

    out, err = _call(tenant_id=random_tenant.id, username="alice")

    assert "ignored in single-tenant mode" in err
    assert "successfully" in out
    assert TenantManager.objects.filter(tenant=default_tenant, tenant_user=default_user).exists()
    assert not TenantManager.objects.filter(tenant=random_tenant, tenant_user=other_user).exists()


@override_settings(ENABLE_MULTI_TENANT_MODE=True)
@pytest.mark.parametrize("tenant_id", [None, ""])
def test_multi_tenant_mode_requires_tenant_id(default_tenant, tenant_id):
    kwargs = {"username": "alice"}
    if tenant_id is not None:
        kwargs["tenant_id"] = tenant_id

    with pytest.raises(CommandError, match="tenant_id is required"):
        _call(**kwargs)

    assert not TenantManager.objects.exists()


@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_rejects_empty_username(default_tenant):
    with pytest.raises(CommandError, match="username is required"):
        _call(tenant_id=default_tenant.id, username="")

    assert not TenantManager.objects.exists()


@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_rejects_nonexistent_tenant():
    with pytest.raises(CommandError, match="does not exist"):
        _call(tenant_id="not-exists", username="alice")


@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_rejects_nonexistent_user(random_tenant):
    _create_data_source(random_tenant, DataSourceTypeEnum.REAL)

    with pytest.raises(CommandError, match="real user \\[alice\\] does not exist"):
        _call(tenant_id=random_tenant.id, username="alice")

    assert not TenantManager.objects.filter(tenant=random_tenant).exists()


@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_rejects_virtual_user(random_tenant):
    virtual_ds = _create_data_source(random_tenant, DataSourceTypeEnum.VIRTUAL)
    _create_tenant_user(random_tenant, virtual_ds, "alice")

    with pytest.raises(CommandError, match="real user \\[alice\\] does not exist"):
        _call(tenant_id=random_tenant.id, username="alice")

    assert not TenantManager.objects.filter(tenant=random_tenant).exists()


@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_rejects_builtin_management_user(random_tenant):
    builtin_ds = DataSource.objects.get(
        owner_tenant_id=random_tenant.id,
        type=DataSourceTypeEnum.BUILTIN_MANAGEMENT,
    )
    _create_tenant_user(random_tenant, builtin_ds, "builtin_admin")

    with pytest.raises(CommandError, match="real user \\[builtin_admin\\] does not exist"):
        _call(tenant_id=random_tenant.id, username="builtin_admin")

    assert not TenantManager.objects.filter(tenant=random_tenant).exists()


@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_rejects_collaborative_user_from_other_tenant(default_tenant, random_tenant):
    source_real_ds = _create_data_source(default_tenant, DataSourceTypeEnum.REAL)
    # 协同到 random_tenant 下的外部实名用户（owner_tenant_id != random_tenant.id）
    _create_tenant_user(random_tenant, source_real_ds, "collab_alice")

    with pytest.raises(CommandError, match="real user \\[collab_alice\\] does not exist"):
        _call(tenant_id=random_tenant.id, username="collab_alice")

    assert not TenantManager.objects.filter(tenant=random_tenant).exists()


@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_rejects_user_in_another_tenant(default_tenant, random_tenant):
    other_ds = _create_data_source(default_tenant, DataSourceTypeEnum.REAL)
    _create_tenant_user(default_tenant, other_ds, "alice")

    with pytest.raises(CommandError, match="real user \\[alice\\] does not exist"):
        _call(tenant_id=random_tenant.id, username="alice")

    assert not TenantManager.objects.filter(tenant=random_tenant).exists()


@override_settings(ENABLE_MULTI_TENANT_MODE=True)
def test_idempotent_when_user_is_already_manager(random_tenant):
    real_ds = _create_data_source(random_tenant, DataSourceTypeEnum.REAL)
    tenant_user = _create_tenant_user(random_tenant, real_ds, "alice")

    _call(tenant_id=random_tenant.id, username="alice")
    out, err = _call(tenant_id=random_tenant.id, username="alice")

    assert err == ""
    assert "skip" in out
    assert TenantManager.objects.filter(tenant=random_tenant, tenant_user=tenant_user).count() == 1
