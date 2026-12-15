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
from contextlib import contextmanager
from typing import Dict, Iterator, List, Set, Type

from django.core.management import call_command
from django.db import connection, models, transaction
from django.db.models import Q
from django.db.models.signals import post_save
from django.utils import timezone

from bkuser.apps.data_source.constants import DataSourceTypeEnum, DataSourceUsernameGenerateRule
from bkuser.apps.data_source.models import (
    DataSource,
    DataSourceDepartment,
    DataSourceDepartmentUserRelation,
    DataSourceUser,
    DataSourceUserLeaderRelation,
    DataSourceUsernameGenerateConfig,
    LocalDataSourceIdentityInfo,
)
from bkuser.apps.idp.constants import IdpStatus
from bkuser.apps.idp.data_models import gen_data_source_match_rule_of_local
from bkuser.apps.idp.models import Idp, IdpPlugin
from bkuser.apps.sync.handlers import (
    set_data_source_sync_periodic_task,
    sync_identity_infos_and_notify_after_modify_data_source,
)
from bkuser.apps.sync.loggers import TaskLogger
from bkuser.apps.sync.models import DataSourceSyncTask
from bkuser.apps.sync.syncers import (
    DataSourceDepartmentRelationSyncer,
    DataSourceUserDeptRelationSyncer,
    DataSourceUserLeaderRelationSyncer,
)
from bkuser.apps.tenant.models import (
    Tenant,
    TenantDepartment,
    TenantDepartmentIDRecord,
    TenantUser,
    TenantUserCustomField,
    TenantUserIDGenerateConfig,
)
from bkuser.biz.idp_data_source import IdpDataSourceRelationHandler
from bkuser.idp_plugins.constants import BuiltinIdpPluginEnum
from bkuser.idp_plugins.local.plugin import LocalIdpPluginConfig
from bkuser.plugins.local.models import LocalDataSourcePluginConfig
from bkuser.plugins.models import RawDataSourceDepartment, RawDataSourceUser
from bkuser.upgrade.v2.constants import DEFAULT_RESERVE_ID_GAP, MIGRATION_OPERATOR
from bkuser.upgrade.v2.plans import MigrationPlan, PlannedDataSource, PlannedDepartment, PlannedUser

logger = logging.getLogger(__name__)


class MigrationConflictError(Exception):
    """v3 中已存在与迁移数据冲突的数据（通常是 ID 已被其他数据占用）"""


class MigrationTakenOverError(Exception):
    """已迁移的数据源已被 v3 同步接管，再次迁移会覆盖 v3 中的变更"""


class _SyncerContext:
    """复用 v3 关系同步器时所需的最小上下文（同步器只使用其中的 logger）"""

    def __init__(self):
        self.logger = TaskLogger()


@contextmanager
def suppress_data_source_side_effects() -> Iterator[None]:
    """迁移期间屏蔽数据源保存后的副作用：

    - 为没有账密信息的本地用户初始化密码并发送通知
    - 创建 / 更新定时同步任务
    """
    receivers = [sync_identity_infos_and_notify_after_modify_data_source, set_data_source_sync_periodic_task]
    disconnected = [r for r in receivers if post_save.disconnect(r, sender=DataSource)]
    try:
        yield
    finally:
        for receiver in disconnected:
            post_save.connect(receiver, sender=DataSource)


class MigrationWriter:
    """将迁移计划幂等地写入 v3（可重复执行，用于并行期增量追平）"""

    batch_size = 500

    def __init__(self, plan: MigrationPlan, reserve_id_gap: int = DEFAULT_RESERVE_ID_GAP):
        self.plan = plan
        self.tenant_id = plan.tenant_id
        self.reserve_id_gap = reserve_id_gap
        self.logs: List[str] = []

    def apply(self, force: bool = False) -> None:
        self._ensure_tenant()
        if conflicts := self.find_conflicts():
            raise MigrationConflictError(
                f"{len(conflicts)} conflicts found, the v3 database must be initialized by this command "
                + f"(deploy with skipInitDefaultTenant=true), samples: {conflicts[:20]}"
            )
        if not force:
            self._check_not_taken_over()

        with suppress_data_source_side_effects():
            for ds in self.plan.data_sources:
                self._upsert_data_source(ds)

            self._upsert_custom_fields()

            for ds in self.plan.data_sources:
                with transaction.atomic():
                    data_source = DataSource.objects.get(id=ds.id)
                    self._sync_departments(data_source)
                    self._sync_users(data_source)

            self._bind_local_idp()

    # ---------------------------------------- 前置准备与检查 ----------------------------------------

    def _ensure_tenant(self) -> None:
        """未初始化租户时，先预留自增 ID 区间，再复用 v3 标准流程初始化默认租户（内置管理员 / 认证源等）"""
        if Tenant.objects.filter(id=self.tenant_id).exists():
            return

        self._reserve_auto_increment()
        call_command("init_default_tenant")
        self._log(f"tenant {self.tenant_id} initialized")

        if not Tenant.objects.filter(id=self.tenant_id).exists():
            raise MigrationConflictError(f"tenant {self.tenant_id} not found after init_default_tenant")

    def _reserve_auto_increment(self) -> None:
        """避免 v3 内置数据占用 v2 的 ID（包括并行期 v2 新增数据会用到的 ID）"""
        targets: Dict[Type[models.Model], int] = {
            DataSource: self.plan.max_v2_category_id,
            DataSourceUser: self.plan.max_v2_profile_id,
            DataSourceDepartment: self.plan.max_v2_department_id,
            TenantDepartment: self.plan.max_v2_department_id,
        }
        with connection.cursor() as cursor:
            for model, max_id in targets.items():
                next_id = int(max_id) + self.reserve_id_gap + 1
                cursor.execute(f"ALTER TABLE `{model._meta.db_table}` AUTO_INCREMENT = {next_id}")
                self._log(f"reserve auto increment of {model._meta.db_table}: {next_id}")

    def find_conflicts(self) -> List[str]:
        """查找 v3 中占用了迁移 ID 的其他数据（如未预留 ID 就初始化了租户，内置数据会占用 v2 的 ID）"""
        return [
            *self._find_data_source_conflicts(),
            *self._find_user_conflicts(),
            *self._find_department_conflicts(),
        ]

    def _find_data_source_conflicts(self) -> List[str]:
        planned_ds = {ds.id: ds for ds in self.plan.data_sources}
        return [
            f"data source {data_source.id} is occupied by {data_source.name}"
            for data_source in DataSource.objects.filter(id__in=planned_ds.keys())
            if (data_source.owner_tenant_id, data_source.type, data_source.plugin_id)
            != (self.tenant_id, DataSourceTypeEnum.REAL, planned_ds[data_source.id].plugin_id)
        ]

    def _find_user_conflicts(self) -> List[str]:
        expected_user_ds = {u.id: u.data_source_id for u in self.plan.users}
        conflicts = [
            f"data source user {user_id} is occupied by data source {ds_id}"
            for user_id, ds_id in DataSourceUser.objects.filter(id__in=expected_user_ds.keys()).values_list(
                "id", "data_source_id"
            )
            if ds_id != expected_user_ds[user_id]
        ]

        expected_tenant_user_ids = {u.tenant_user_id: u.id for u in self.plan.users}
        conflicts += [
            f"tenant user {tenant_user_id} is occupied by data source user {ds_user_id}"
            for tenant_user_id, ds_user_id in TenantUser.objects.filter(
                tenant_id=self.tenant_id, id__in=expected_tenant_user_ids.keys()
            ).values_list("id", "data_source_user_id")
            if ds_user_id != expected_tenant_user_ids[tenant_user_id]
        ]
        return conflicts

    def _find_department_conflicts(self) -> List[str]:
        expected_dept_ds = {d.id: d.data_source_id for d in self.plan.departments}
        conflicts = [
            f"data source department {dept_id} is occupied by data source {ds_id}"
            for dept_id, ds_id in DataSourceDepartment.objects.filter(id__in=expected_dept_ds.keys()).values_list(
                "id", "data_source_id"
            )
            if ds_id != expected_dept_ds[dept_id]
        ]
        conflicts += [
            f"tenant department {dept_id} is occupied by data source department {ds_dept_id}"
            for dept_id, ds_dept_id in TenantDepartment.objects.filter(id__in=expected_dept_ds.keys()).values_list(
                "id", "data_source_department_id"
            )
            if ds_dept_id != dept_id
        ]
        return conflicts

    def _check_not_taken_over(self) -> None:
        """切换后数据源由 v3 自身的同步 / 导入维护，此时再迁移会删除 v3 中新增的数据"""
        ds_ids = [ds.id for ds in self.plan.data_sources]
        if taken_over := sorted(
            set(DataSourceSyncTask.objects.filter(data_source_id__in=ds_ids).values_list("data_source_id", flat=True))
        ):
            raise MigrationTakenOverError(
                f"data sources {taken_over} have been synced by v3, refuse to migrate again (use --force to override)"
            )

    # ---------------------------------------- 数据源 & 字段 ----------------------------------------

    def _upsert_data_source(self, ds: PlannedDataSource) -> None:
        """插件配置只在首次创建时写入，重复执行时不覆盖管理员在 v3 中的修改"""
        if not DataSource.objects.filter(id=ds.id).exists():
            with transaction.atomic():
                data_source = DataSource(
                    id=ds.id,
                    name=ds.name,
                    owner_tenant_id=self.tenant_id,
                    type=DataSourceTypeEnum.REAL,
                    plugin_id=ds.plugin_id,
                    plugin_config={},
                    sync_config={},
                    field_mapping=[],
                    creator=MIGRATION_OPERATOR,
                    updater=MIGRATION_OPERATOR,
                )
                data_source.save(force_insert=True)
                # 非本地数据源（LDAP 等）的连接配置需切换前在页面上配置
                if ds.is_local:
                    # 需通过 set_plugin_cfg 写入，固定初始密码等敏感字段才会被加密存储
                    data_source.set_plugin_cfg(LocalDataSourcePluginConfig(**ds.local_plugin_config))
                # 用户名前后缀只能在创建数据源时设置，后续的同步 / 导入 / 页面新建用户都会按该后缀生成用户名
                if ds.username_suffix:
                    DataSourceUsernameGenerateConfig.objects.create(
                        data_source=data_source,
                        rule=DataSourceUsernameGenerateRule.ADD_AFFIX,
                        suffix=ds.username_suffix,
                    )
            self._log(f"data source {ds.id} ({ds.name}) created")

        TenantUserIDGenerateConfig.objects.update_or_create(
            data_source_id=ds.id,
            defaults={
                "target_tenant_id": self.tenant_id,
                "rule": ds.tenant_user_id_rule,
                "domain": ds.domain or None,
            },
        )

    def _upsert_custom_fields(self) -> None:
        for f in self.plan.custom_fields:
            field, created = TenantUserCustomField.objects.get_or_create(
                tenant_id=self.tenant_id,
                name=f.name,
                defaults={
                    "display_name": f.display_name,
                    "data_type": f.data_type,
                    "required": f.required,
                    "unique": f.unique,
                    "default": f.default,
                    "options": f.options,
                    "use_digit_option_id": f.use_digit_option_id,
                },
            )
            # 已存在的字段不覆盖，但存在重复值时必须取消唯一性，否则 v3 的同步 / 导入会失败
            if not created and field.unique and not f.unique:
                field.unique = False
                field.save(update_fields=["unique", "updated_at"])
                self._log(f"custom field {f.name} downgraded to non-unique")

    # ---------------------------------------- 部门 ----------------------------------------

    def _sync_departments(self, data_source: DataSource) -> None:
        planned = self.plan.departments_of(data_source.id)
        planned_map = {d.id: d for d in planned}
        exists = {d.id: d for d in DataSourceDepartment.objects.filter(data_source=data_source)}

        if waiting_delete_ids := set(exists) - set(planned_map):
            DataSourceDepartmentUserRelation.objects.filter(department_id__in=waiting_delete_ids).delete()
            TenantDepartment.objects.filter(data_source_department_id__in=waiting_delete_ids).delete()
            DataSourceDepartment.objects.filter(id__in=waiting_delete_ids).delete()

        waiting_create, waiting_update = [], []
        for d in planned:
            if d.id not in exists:
                waiting_create.append(
                    DataSourceDepartment(id=d.id, data_source=data_source, code=d.code, name=d.name, extras=d.extras)
                )
                continue

            dept = exists[d.id]
            if (dept.code, dept.name, dept.extras) != (d.code, d.name, d.extras):
                dept.code, dept.name, dept.extras, dept.updated_at = d.code, d.name, d.extras, timezone.now()
                waiting_update.append(dept)

        DataSourceDepartment.objects.bulk_create(waiting_create, batch_size=self.batch_size)
        DataSourceDepartment.objects.bulk_update(
            waiting_update, fields=["code", "name", "extras", "updated_at"], batch_size=self.batch_size
        )

        exists_tenant_dept_ids = set(
            TenantDepartment.objects.filter(tenant_id=self.tenant_id, data_source=data_source).values_list(
                "id", flat=True
            )
        )
        TenantDepartment.objects.bulk_create(
            [
                TenantDepartment(
                    id=d.id, tenant_id=self.tenant_id, data_source_department_id=d.id, data_source=data_source
                )
                for d in planned
                if d.id not in exists_tenant_dept_ids
            ],
            batch_size=self.batch_size,
        )

        self._upsert_department_id_records(data_source, planned)

        raw_departments = [RawDataSourceDepartment(code=d.code, name=d.name, parent=d.parent_code) for d in planned]
        DataSourceDepartmentRelationSyncer(
            ctx=_SyncerContext(),  # type: ignore[arg-type]
            data_source=data_source,
            raw_departments=raw_departments,
            overwrite=True,
            incremental=False,
        ).sync()

        self._log(
            f"data source {data_source.id}: departments created {len(waiting_create)}, "
            + f"updated {len(waiting_update)}, deleted {len(waiting_delete_ids)}"
        )

    def _upsert_department_id_records(self, data_source: DataSource, planned: List[PlannedDepartment]) -> None:
        """保证 (租户, 数据源, code) -> 租户部门 ID 与迁移的部门 ID 一致，使后续同步 / 导入复用 v2 部门 ID"""
        planned_ids = {d.id for d in planned}
        records = TenantDepartmentIDRecord.objects.filter(tenant_id=self.tenant_id, data_source=data_source)

        # 部门改名 / 移动后 code（组织路径）会变化，旧 code 的记录指向的 ID 已被占用，必须清理，否则复用时会主键冲突
        current_codes = {d.code for d in planned}
        records.filter(tenant_department_id__in=planned_ids).exclude(code__in=current_codes).delete()

        exists = {r.code: r for r in records}
        waiting_create, waiting_update = [], []
        for d in planned:
            record = exists.get(d.code)
            if record is None:
                waiting_create.append(
                    TenantDepartmentIDRecord(
                        tenant_id=self.tenant_id, data_source=data_source, code=d.code, tenant_department_id=d.id
                    )
                )
            elif record.tenant_department_id != d.id:
                record.tenant_department_id = d.id
                waiting_update.append(record)

        TenantDepartmentIDRecord.objects.bulk_create(waiting_create, batch_size=self.batch_size)
        TenantDepartmentIDRecord.objects.bulk_update(
            waiting_update, fields=["tenant_department_id"], batch_size=self.batch_size
        )

    # ---------------------------------------- 用户 ----------------------------------------

    def _sync_users(self, data_source: DataSource) -> None:
        planned = self.plan.users_of(data_source.id)
        planned_ids = {u.id for u in planned}
        exists_ids = set(DataSourceUser.objects.filter(data_source=data_source).values_list("id", flat=True))

        if waiting_delete_ids := exists_ids - planned_ids:
            self._delete_users(waiting_delete_ids)

        created, updated = self._upsert_data_source_users(data_source, planned)
        if data_source.is_local:
            self._upsert_identity_infos(data_source, planned)
        self._upsert_tenant_users(data_source, planned)

        raw_users = [
            RawDataSourceUser(
                code=u.code,
                properties={"username": u.username},
                leaders=u.leader_codes,
                departments=u.department_codes,
            )
            for u in planned
        ]
        relation_kwargs = {
            "ctx": _SyncerContext(),
            "data_source": data_source,
            "raw_users": raw_users,
            "exists_user_ids_before_sync": planned_ids,
            "overwrite": True,
            "incremental": False,
        }
        DataSourceUserLeaderRelationSyncer(**relation_kwargs).sync()  # type: ignore[arg-type]
        DataSourceUserDeptRelationSyncer(**relation_kwargs).sync()  # type: ignore[arg-type]

        self._log(
            f"data source {data_source.id}: users created {created}, updated {updated}, "
            + f"deleted {len(waiting_delete_ids)}"
        )

    @staticmethod
    def _delete_users(user_ids: Set[int]) -> None:
        DataSourceDepartmentUserRelation.objects.filter(user_id__in=user_ids).delete()
        DataSourceUserLeaderRelation.objects.filter(Q(user_id__in=user_ids) | Q(leader_id__in=user_ids)).delete()
        TenantUser.objects.filter(data_source_user_id__in=user_ids).delete()
        DataSourceUser.objects.filter(id__in=user_ids).delete()

    def _upsert_data_source_users(self, data_source: DataSource, planned: List[PlannedUser]) -> tuple[int, int]:
        fields = ["code", "username", "full_name", "email", "phone", "phone_country_code", "logo", "extras"]
        exists = {u.id: u for u in DataSourceUser.objects.filter(data_source=data_source)}

        waiting_create, waiting_update = [], []
        for u in planned:
            user = exists.get(u.id)
            if user is None:
                waiting_create.append(
                    DataSourceUser(id=u.id, data_source=data_source, **{f: getattr(u, f) for f in fields})
                )
                continue

            if any(getattr(user, f) != getattr(u, f) for f in fields):
                for f in fields:
                    setattr(user, f, getattr(u, f))
                user.updated_at = timezone.now()
                waiting_update.append(user)

        DataSourceUser.objects.bulk_create(waiting_create, batch_size=self.batch_size)
        DataSourceUser.objects.bulk_update(waiting_update, fields=[*fields, "updated_at"], batch_size=self.batch_size)
        return len(waiting_create), len(waiting_update)

    def _upsert_identity_infos(self, data_source: DataSource, planned: List[PlannedUser]) -> None:
        """每个本地用户都必须有账密记录（即使密码为空），否则修改数据源时 v3 会为其初始化密码并发送通知"""
        fields = ["username", "password", "password_updated_at", "password_expired_at"]
        exists = {i.user_id: i for i in LocalDataSourceIdentityInfo.objects.filter(data_source=data_source)}

        waiting_create, waiting_update = [], []
        for u in planned:
            info = exists.get(u.id)
            if info is None:
                waiting_create.append(
                    LocalDataSourceIdentityInfo(
                        user_id=u.id,
                        data_source=data_source,
                        username=u.username,
                        password=u.password,
                        password_updated_at=u.password_updated_at,
                        password_expired_at=u.password_expired_at,
                    )
                )
                continue

            if any(getattr(info, f) != getattr(u, f) for f in fields):
                for f in fields:
                    setattr(info, f, getattr(u, f))
                info.updated_at = timezone.now()
                waiting_update.append(info)

        LocalDataSourceIdentityInfo.objects.bulk_create(waiting_create, batch_size=self.batch_size)
        LocalDataSourceIdentityInfo.objects.bulk_update(
            waiting_update, fields=[*fields, "updated_at"], batch_size=self.batch_size
        )

    def _upsert_tenant_users(self, data_source: DataSource, planned: List[PlannedUser]) -> None:
        fields = ["status", "language", "time_zone", "wx_userid", "wx_openid", "account_expired_at"]
        exists = {
            u.data_source_user_id: u
            for u in TenantUser.objects.filter(tenant_id=self.tenant_id, data_source=data_source)
        }

        waiting_create, waiting_update = [], []
        for u in planned:
            tenant_user = exists.get(u.id)
            if tenant_user is None:
                waiting_create.append(
                    TenantUser(
                        id=u.tenant_user_id,
                        tenant_id=self.tenant_id,
                        data_source_user_id=u.id,
                        data_source=data_source,
                        creator=MIGRATION_OPERATOR,
                        updater=MIGRATION_OPERATOR,
                        **{f: getattr(u, f) for f in fields},
                    )
                )
                continue

            if tenant_user.id != u.tenant_user_id:
                # bk_username 作为主键不可变，通常是 v2 中修改了用户名导致
                raise MigrationConflictError(
                    f"bk_username of data source user {u.id} changed: {tenant_user.id} -> {u.tenant_user_id}"
                )

            if any(getattr(tenant_user, f) != getattr(u, f) for f in fields):
                for f in fields:
                    setattr(tenant_user, f, getattr(u, f))
                tenant_user.updated_at = timezone.now()
                waiting_update.append(tenant_user)

        TenantUser.objects.bulk_create(waiting_create, batch_size=self.batch_size)
        TenantUser.objects.bulk_update(waiting_update, fields=[*fields, "updated_at"], batch_size=self.batch_size)

    # ---------------------------------------- 认证源 ----------------------------------------

    def _bind_local_idp(self) -> None:
        """将迁移的本地数据源加入租户实名账密登录认证源的生效范围（不存在则创建）"""
        local_ds_ids = [ds.id for ds in self.plan.data_sources if ds.is_local]
        if not local_ds_ids:
            return

        idp_ids = IdpDataSourceRelationHandler.get_real_idp_ids_with_orphan(self.tenant_id)
        idp = Idp.objects.filter(id__in=idp_ids, plugin_id=BuiltinIdpPluginEnum.LOCAL).first()
        if idp is None:
            plugin = IdpPlugin.objects.get(id=BuiltinIdpPluginEnum.LOCAL)
            idp = Idp.objects.create(
                owner_tenant_id=self.tenant_id,
                name=plugin.name,
                status=IdpStatus.ENABLED,
                plugin=plugin,
                plugin_config=LocalIdpPluginConfig(),
                creator=MIGRATION_OPERATOR,
                updater=MIGRATION_OPERATOR,
            )
            self._log(f"local idp {idp.id} created")

        match_rules = IdpDataSourceRelationHandler.get_real_match_rules(idp)
        bound_ds_ids = {rule.data_source_id for rule in match_rules}
        match_rules += [gen_data_source_match_rule_of_local(i) for i in local_ds_ids if i not in bound_ds_ids]
        IdpDataSourceRelationHandler.set_real_relations_from_match_rules(idp, match_rules)

    def _log(self, msg: str) -> None:
        logger.info(msg)
        self.logs.append(msg)
