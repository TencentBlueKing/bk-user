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
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Dict, List

import pytest
from bkuser.apps.data_source.constants import DataSourceTypeEnum, DataSourceUsernameGenerateRule
from bkuser.apps.data_source.models import (
    DataSource,
    DataSourceDepartmentRelation,
    DataSourceUser,
    DataSourceUserLeaderRelation,
    DataSourceUsernameGenerateConfig,
    LocalDataSourceIdentityInfo,
)
from bkuser.apps.sync.constants import SyncTaskStatus, SyncTaskTrigger
from bkuser.apps.sync.handlers import (
    set_data_source_sync_periodic_task,
    sync_identity_infos_and_notify_after_modify_data_source,
)
from bkuser.apps.sync.loggers import TaskLogger
from bkuser.apps.sync.models import DataSourceSyncTask
from bkuser.apps.sync.recorders import ChangeLogRecorder
from bkuser.apps.sync.syncers import (
    DataSourceDepartmentRelationSyncer,
    DataSourceDepartmentSyncer,
    DataSourceUserSyncer,
    TenantDepartmentSyncer,
    TenantUserSyncer,
)
from bkuser.apps.tenant.constants import TenantUserIdRuleEnum
from bkuser.apps.tenant.models import (
    Tenant,
    TenantDepartment,
    TenantDepartmentIDRecord,
    TenantManager,
    TenantUser,
    TenantUserCustomField,
    TenantUserIDGenerateConfig,
)
from bkuser.biz.idp_data_source import IdpDataSourceRelationHandler
from bkuser.common.constants import SENSITIVE_MASK
from bkuser.plugins.local.utils import gen_dept_code
from bkuser.plugins.models import RawDataSourceDepartment, RawDataSourceUser
from bkuser.upgrade.v2.models import V2Profile
from bkuser.upgrade.v2.planner import MigrationPlanner
from bkuser.upgrade.v2.plans import MigrationPlan
from bkuser.upgrade.v2.verifier import MigrationVerifier, TakeoverChecker
from bkuser.upgrade.v2.writer import (
    MigrationConflictError,
    MigrationTakenOverError,
    MigrationWriter,
    suppress_data_source_side_effects,
)
from django.core.management import call_command
from django.db.models.signals import post_save

from tests.upgrade.conftest import (
    DEFAULT_CATEGORY_ID,
    INIT_PASSWORD,
    LDAP_CATEGORY_ID,
    ZHANGSAN_PASSWORD,
    _profile,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _skip_reserve_auto_increment(monkeypatch):
    # ALTER TABLE 会隐式提交事务，破坏单测的事务隔离（预留逻辑单独测试）
    monkeypatch.setattr(MigrationWriter, "_reserve_auto_increment", lambda self: None)


@pytest.fixture
def plan(v2_dataset, plan_options, builtin_field_names) -> MigrationPlan:
    return MigrationPlanner(v2_dataset, plan_options, builtin_field_names).plan()


@pytest.fixture
def migrated(plan) -> MigrationPlan:
    MigrationWriter(plan).apply()
    return plan


def _tenant_user_ids(data_source_id: int) -> Dict[str, int]:
    return dict(TenantUser.objects.filter(data_source_id=data_source_id).values_list("id", "data_source_user_id"))


def _tenant_dept_ids(data_source_id: int) -> set:
    return set(TenantDepartment.objects.filter(data_source_id=data_source_id).values_list("id", flat=True))


class TestApply:
    def test_initialize_tenant(self, migrated):
        assert Tenant.objects.filter(id="default", is_default=True).exists()
        assert TenantManager.objects.filter(
            tenant_id="default", tenant_user__data_source__type=DataSourceTypeEnum.BUILTIN_MANAGEMENT
        ).exists()
        # bk_username 为 admin 的是从 v2 平移过来的实名用户，而不是 v3 内置的虚拟用户
        admin = TenantUser.objects.get(id="admin")
        assert (admin.data_source_id, admin.data_source_user_id) == (DEFAULT_CATEGORY_ID, 900101)
        assert not TenantUser.objects.filter(
            data_source__type=DataSourceTypeEnum.VIRTUAL, data_source_user__username="admin"
        ).exists()

    def test_preserve_ids(self, migrated):
        assert DataSource.objects.get(id=DEFAULT_CATEGORY_ID).plugin_id == "local"
        assert DataSource.objects.get(id=LDAP_CATEGORY_ID).plugin_id == "ldap"

        assert _tenant_user_ids(DEFAULT_CATEGORY_ID) == {"admin": 900101, "zhangsan": 900102, "lisi": 900103}
        assert _tenant_user_ids(LDAP_CATEGORY_ID) == {"ldapuser1@ldap.corp": 900111, "ldapuser2@ldap.corp": 900112}
        assert _tenant_dept_ids(DEFAULT_CATEGORY_ID) == {900201, 900202, 900203}
        assert _tenant_dept_ids(LDAP_CATEGORY_ID) == {900211, 900212}

        relation = DataSourceDepartmentRelation.objects.get(department_id=900202)
        assert relation.parent.department_id == 900201

    def test_username_suffix(self, migrated):
        cfg = DataSourceUsernameGenerateConfig.objects.get(data_source_id=LDAP_CATEGORY_ID)
        assert (cfg.rule, cfg.suffix) == (DataSourceUsernameGenerateRule.ADD_AFFIX, "_ldap.corp")
        assert not DataSourceUsernameGenerateConfig.objects.filter(data_source_id=DEFAULT_CATEGORY_ID).exists()

        id_cfg = TenantUserIDGenerateConfig.objects.get(data_source_id=LDAP_CATEGORY_ID)
        assert (id_cfg.rule, id_cfg.domain) == (TenantUserIdRuleEnum.RAW_USERNAME_WITH_DOMAIN, "ldap.corp")
        assert DataSourceUser.objects.get(id=900111).username == "ldapuser1_ldap.corp"

    def test_department_id_records(self, migrated):
        records = dict(
            TenantDepartmentIDRecord.objects.filter(data_source_id=DEFAULT_CATEGORY_ID).values_list(
                "code", "tenant_department_id"
            )
        )
        assert records == {
            gen_dept_code("总公司"): 900201,
            gen_dept_code("总公司/研发部"): 900202,
            gen_dept_code("总公司/产品部"): 900203,
        }

    def test_local_login(self, migrated):
        data_source = DataSource.objects.get(id=DEFAULT_CATEGORY_ID)
        assert IdpDataSourceRelationHandler.can_login_by_password(data_source)

        assert LocalDataSourceIdentityInfo.objects.get(user_id=900102).check_password(ZHANGSAN_PASSWORD)
        # 没有密码的用户也有账密记录，避免修改数据源时被初始化密码并发送通知
        assert LocalDataSourceIdentityInfo.objects.get(user_id=900103).password == ""
        assert not LocalDataSourceIdentityInfo.objects.filter(data_source_id=LDAP_CATEGORY_ID).exists()

    def test_password_settings(self, migrated):
        data_source = DataSource.objects.get(id=DEFAULT_CATEGORY_ID)
        cfg = data_source.get_plugin_cfg()
        assert (cfg.password_rule.min_length, cfg.password_expire.valid_time) == (10, 180)
        assert cfg.password_initial.fixed_password == INIT_PASSWORD
        # 固定初始密码作为敏感信息加密存储，DB 中的 plugin_config 只保留掩码
        # 注：get_plugin_cfg 会把敏感信息回填到实例的 plugin_config 中，因此需要重新查询
        stored_cfg = DataSource.objects.get(id=DEFAULT_CATEGORY_ID).plugin_config
        assert stored_cfg["password_initial"]["fixed_password"] == SENSITIVE_MASK
        assert DataSource.objects.get(id=LDAP_CATEGORY_ID).plugin_config == {}

    def test_password_settings_not_overwritten(self, migrated):
        data_source = DataSource.objects.get(id=DEFAULT_CATEGORY_ID)
        cfg = data_source.get_plugin_cfg()
        cfg.password_expire.valid_time = 30
        data_source.set_plugin_cfg(cfg)

        MigrationWriter(migrated).apply()

        assert DataSource.objects.get(id=DEFAULT_CATEGORY_ID).get_plugin_cfg().password_expire.valid_time == 30

    def test_custom_field_downgraded_on_rerun(self, migrated):
        """已存在的唯一性字段，在存在重复值时会被取消唯一性"""
        TenantUserCustomField.objects.filter(tenant_id="default", name="employee_id").update(unique=True)

        MigrationWriter(migrated).apply()

        assert TenantUserCustomField.objects.get(tenant_id="default", name="employee_id").unique is False

    def test_user_attributes(self, migrated):
        zhangsan = TenantUser.objects.select_related("data_source_user").get(id="zhangsan")
        assert (zhangsan.language, zhangsan.time_zone, zhangsan.wx_userid) == ("en", "Asia/Tokyo", "wx-zhangsan")
        assert zhangsan.data_source_user.extras == {"position": "1", "employee_id": "E001", "hobby": ["0", "1"]}
        assert TenantUser.objects.get(id="lisi").status == "disabled"

    def test_verify_passed(self, migrated):
        assert MigrationVerifier(migrated).verify() == []

    def test_idempotent(self, migrated):
        before = (DataSourceUser.objects.count(), TenantDepartment.objects.count(), TenantUser.objects.count())
        MigrationWriter(migrated).apply()

        assert (DataSourceUser.objects.count(), TenantDepartment.objects.count(), TenantUser.objects.count()) == before
        assert MigrationVerifier(migrated).verify() == []

    def test_incremental(self, v2_dataset, plan_options, builtin_field_names, migrated):
        # v2 在并行期内：新增用户、删除用户、部门改名
        v2_dataset.profiles.append(_profile(900106, DEFAULT_CATEGORY_ID, "zhaoliu"))
        lisi: V2Profile = next(p for p in v2_dataset.profiles if p.username == "lisi")
        lisi.enabled = False
        next(d for d in v2_dataset.departments if d.id == 900202).name = "技术部"

        plan = MigrationPlanner(v2_dataset, plan_options, builtin_field_names).plan()
        MigrationWriter(plan).apply()

        assert MigrationVerifier(plan).verify() == []
        assert _tenant_user_ids(DEFAULT_CATEGORY_ID) == {"admin": 900101, "zhangsan": 900102, "zhaoliu": 900106}
        assert not DataSourceUserLeaderRelation.objects.filter(leader_id=900103).exists()
        # 部门改名后 ID 不变，且 ID 复用记录只保留新的组织路径
        assert 900202 in _tenant_dept_ids(DEFAULT_CATEGORY_ID)
        records = TenantDepartmentIDRecord.objects.filter(tenant_department_id=900202)
        assert list(records.values_list("code", flat=True)) == [gen_dept_code("总公司/技术部")]

    def test_refuse_when_taken_over(self, migrated):
        DataSourceSyncTask.objects.create(
            data_source_id=DEFAULT_CATEGORY_ID, status=SyncTaskStatus.SUCCESS, trigger=SyncTaskTrigger.MANUAL
        )

        with pytest.raises(MigrationTakenOverError):
            MigrationWriter(migrated).apply()

        MigrationWriter(migrated).apply(force=True)

    def test_conflict_with_existing_data(self, plan):
        call_command("init_default_tenant")
        builtin_ds = DataSource.objects.get(owner_tenant_id="default", type=DataSourceTypeEnum.BUILTIN_MANAGEMENT)
        DataSourceUser.objects.create(id=900102, data_source=builtin_ds, code="x", username="x", full_name="x")

        with pytest.raises(MigrationConflictError):
            MigrationWriter(plan).apply()


class TestVerify:
    def test_detect_missing_relation(self, migrated):
        DataSourceUserLeaderRelation.objects.filter(user_id=900102).delete()

        issues = {i.code: i for i in MigrationVerifier(migrated).verify()}
        assert issues["user_leader_relation_missing"].samples == [f"{DEFAULT_CATEGORY_ID}:(900102, 900103)"]

    def test_detect_changed_tenant_department(self, migrated):
        TenantDepartment.objects.filter(id=900203).delete()

        issues = {i.code: i for i in MigrationVerifier(migrated).verify()}
        assert issues["tenant_department_id_mismatch"].samples == ["900203"]


def _sync_ctx():
    return SimpleNamespace(logger=TaskLogger(), recorder=ChangeLogRecorder())


class TestTakeover:
    def test_local_import_reuses_migrated_ids(self, migrated):
        """模拟切换后在本地数据源全量导入 Excel：code 对齐后只会更新，ID 均不变"""
        data_source = DataSource.objects.get(id=DEFAULT_CATEGORY_ID)
        tenant = Tenant.objects.get(id="default")
        orgs = ["总公司", "总公司/研发部", "总公司/产品部"]
        raw_departments = [
            RawDataSourceDepartment(
                code=gen_dept_code(org),
                name=org.rpartition("/")[2],
                parent=gen_dept_code(org.rpartition("/")[0]) if "/" in org else None,
            )
            for org in orgs
        ]
        raw_users = [
            RawDataSourceUser(
                code=username,
                properties={"username": username, "full_name": username, "email": f"{username}@example.com"},
                leaders=leaders,
                departments=[gen_dept_code(org) for org in user_orgs],
            )
            for username, user_orgs, leaders in [
                ("admin", [], []),
                ("zhangsan", ["总公司/研发部"], ["lisi"]),
                ("lisi", ["总公司"], []),
            ]
        ]

        dept_kwargs = {"data_source": data_source, "raw_departments": raw_departments}
        DataSourceDepartmentSyncer(_sync_ctx(), overwrite=True, incremental=False, **dept_kwargs).sync()
        DataSourceDepartmentRelationSyncer(_sync_ctx(), overwrite=True, incremental=False, **dept_kwargs).sync()
        DataSourceUserSyncer(_sync_ctx(), data_source, raw_users, overwrite=True, incremental=False).sync()
        TenantDepartmentSyncer(_sync_ctx(), data_source, tenant).sync()
        TenantUserSyncer(_sync_ctx(), data_source, tenant).sync()

        assert _tenant_user_ids(DEFAULT_CATEGORY_ID) == {"admin": 900101, "zhangsan": 900102, "lisi": 900103}
        assert _tenant_dept_ids(DEFAULT_CATEGORY_ID) == {900201, 900202, 900203}

    def test_ldap_sync_reuses_migrated_users(self, migrated):
        """模拟切换后 LDAP 全量同步（插件提供原始用户名）：已迁移的用户只会更新，
        新增用户的 bk_username 为 原始用户名@登录域，数据源用户名带上后缀
        """
        data_source = DataSource.objects.get(id=LDAP_CATEGORY_ID)
        tenant = Tenant.objects.get(id="default")
        raw_users = [
            RawDataSourceUser(
                code=code,
                properties={"username": username, "full_name": username, "email": f"{username}@example.com"},
                leaders=[],
                departments=[],
            )
            for code, username in [("u-uuid-1", "ldapuser1"), ("u-uuid-2", "ldapuser2"), ("u-uuid-9", "newuser")]
        ]

        DataSourceUserSyncer(_sync_ctx(), data_source, raw_users, overwrite=True, incremental=False).sync()
        TenantUserSyncer(_sync_ctx(), data_source, tenant).sync()

        assert _tenant_user_ids(LDAP_CATEGORY_ID) == {
            "ldapuser1@ldap.corp": 900111,
            "ldapuser2@ldap.corp": 900112,
            "newuser@ldap.corp": DataSourceUser.objects.get(data_source=data_source, code="u-uuid-9").id,
        }
        assert DataSourceUser.objects.get(data_source=data_source, code="u-uuid-9").username == "newuser_ldap.corp"

    def test_takeover_check(self, migrated, monkeypatch):
        class FakeLdapPlugin:
            def __init__(self, *args, **kwargs): ...

            def fetch_departments(self) -> List[RawDataSourceDepartment]:
                return [
                    RawDataSourceDepartment(code="d-uuid-1", name="LDAP-Root", parent=None),
                    RawDataSourceDepartment(code="d-uuid-new", name="New", parent="d-uuid-1"),
                ]

            def fetch_users(self) -> List[RawDataSourceUser]:
                return [
                    RawDataSourceUser(
                        code="u-uuid-1", properties={"username": "ldapuser1"}, leaders=[], departments=[]
                    )
                ]

        data_source = DataSource.objects.get(id=LDAP_CATEGORY_ID)
        monkeypatch.setattr("bkuser.upgrade.v2.verifier.get_plugin_cls", lambda plugin_id: FakeLdapPlugin)
        monkeypatch.setattr(data_source, "get_plugin_cfg", lambda: None)

        result = TakeoverChecker(data_source).check()

        assert (result.matched_users, result.matched_departments) == (1, 1)
        assert result.users_to_delete == ["ldapuser2_ldap.corp (u-uuid-2)"]
        assert result.departments_to_create == ["New (d-uuid-new)"]
        assert result.departments_to_delete == ["LDAP-Sub (d-uuid-2)"]
        assert not result.is_safe

    def test_takeover_check_reject_local(self, migrated):
        with pytest.raises(ValueError, match="local data source"):
            TakeoverChecker(DataSource.objects.get(id=DEFAULT_CATEGORY_ID)).check()


def test_reserve_auto_increment(monkeypatch, plan):
    executed: List[str] = []

    class FakeConnection:
        @contextmanager
        def cursor(self):
            yield SimpleNamespace(execute=executed.append)

    monkeypatch.undo()
    monkeypatch.setattr("bkuser.upgrade.v2.writer.connection", FakeConnection())
    MigrationWriter(plan, reserve_id_gap=1000)._reserve_auto_increment()

    assert executed == [
        "ALTER TABLE `data_source_datasource` AUTO_INCREMENT = 901004",
        "ALTER TABLE `data_source_datasourceuser` AUTO_INCREMENT = 901113",
        "ALTER TABLE `data_source_datasourcedepartment` AUTO_INCREMENT = 901213",
        "ALTER TABLE `tenant_tenantdepartment` AUTO_INCREMENT = 901213",
    ]


def test_suppress_data_source_side_effects():
    receivers = [sync_identity_infos_and_notify_after_modify_data_source, set_data_source_sync_periodic_task]
    for r in receivers:
        post_save.connect(r, sender=DataSource)

    with suppress_data_source_side_effects():
        # disconnect 返回 False 说明当前未连接
        assert not any(post_save.disconnect(r, sender=DataSource) for r in receivers)

    # 退出后恢复连接（同时 disconnect 以还原单测全局配置）
    assert all(post_save.disconnect(r, sender=DataSource) for r in receivers)
