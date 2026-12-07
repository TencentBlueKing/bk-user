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
from dataclasses import dataclass, field
from typing import Dict, List, Set, Tuple

from bkuser.apps.data_source.models import (
    DataSource,
    DataSourceDepartment,
    DataSourceDepartmentRelation,
    DataSourceDepartmentUserRelation,
    DataSourceUser,
    DataSourceUserLeaderRelation,
    DataSourceUsernameGenerateConfig,
    LocalDataSourceIdentityInfo,
)
from bkuser.apps.sync.loggers import TaskLogger
from bkuser.apps.tenant.models import (
    TenantDepartment,
    TenantDepartmentIDRecord,
    TenantUser,
    TenantUserIDGenerateConfig,
)
from bkuser.biz.idp_data_source import IdpDataSourceRelationHandler
from bkuser.plugins.base import get_plugin_cls
from bkuser.upgrade.v2.plans import Issue, IssueCollector, MigrationPlan, PlannedDataSource, PlannedUser


class MigrationVerifier:
    """DB 级对账：逐项核对 v3 中的数据是否与迁移计划完全一致"""

    def __init__(self, plan: MigrationPlan):
        self.plan = plan
        self.collector = IssueCollector()

    def verify(self) -> List[Issue]:
        for ds in self.plan.data_sources:
            if not self._verify_data_source(ds):
                continue

            self._verify_departments(ds)
            self._verify_users(ds, self.plan.users_of(ds.id))

        return self.collector.issues

    def _verify_data_source(self, ds: PlannedDataSource) -> bool:
        data_source = DataSource.objects.filter(id=ds.id).first()
        if not data_source:
            self.collector.error("data_source_missing", "数据源不存在", str(ds.id))
            return False

        cfg = TenantUserIDGenerateConfig.objects.filter(data_source_id=ds.id).first()
        if not cfg or (cfg.target_tenant_id, cfg.rule, cfg.domain or "") != (
            self.plan.tenant_id,
            ds.tenant_user_id_rule,
            ds.domain,
        ):
            self.collector.error("id_generate_config_mismatch", "租户用户 ID 生成规则 / 域名与预期不一致", str(ds.id))

        suffix = (
            DataSourceUsernameGenerateConfig.objects.filter(data_source_id=ds.id)
            .values_list("suffix", flat=True)
            .first()
        )
        if (suffix or "") != ds.username_suffix:
            self.collector.error("username_suffix_mismatch", "用户名后缀与预期不一致", f"{ds.id}:{suffix}")

        if ds.is_local and not IdpDataSourceRelationHandler.can_login_by_password(data_source):
            self.collector.error(
                "local_login_unavailable", "本地数据源未开启账密登录或未关联启用的账密认证源", str(ds.id)
            )

        return True

    def _verify_departments(self, ds: PlannedDataSource):
        planned = self.plan.departments_of(ds.id)
        planned_map = {d.id: d for d in planned}
        code_to_id = {d.code: d.id for d in planned}

        exists = {d.id: d for d in DataSourceDepartment.objects.filter(data_source_id=ds.id)}
        self._compare_ids("department", ds.id, set(planned_map), set(exists))

        for d in planned:
            dept = exists.get(d.id)
            if dept and (dept.code, dept.name) != (d.code, d.name):
                self.collector.error("department_mismatch", "部门 code / 名称与预期不一致", f"{d.id}:{d.name}")

        tenant_dept_ids = set(
            TenantDepartment.objects.filter(
                tenant_id=self.plan.tenant_id, data_source_id=ds.id, id__in=planned_map.keys()
            ).values_list("id", flat=True)
        )
        for dept_id in set(planned_map) - tenant_dept_ids:
            self.collector.error("tenant_department_id_mismatch", "租户部门 ID 与 v2 部门 ID 不一致", str(dept_id))

        records = dict(
            TenantDepartmentIDRecord.objects.filter(tenant_id=self.plan.tenant_id, data_source_id=ds.id).values_list(
                "code", "tenant_department_id"
            )
        )
        for code, dept_id in code_to_id.items():
            if records.get(code) != dept_id:
                self.collector.error(
                    "department_id_record_mismatch", "部门 ID 复用记录缺失或不一致，后续同步将生成新 ID", str(dept_id)
                )

        actual_parents = dict(
            DataSourceDepartmentRelation.objects.filter(data_source_id=ds.id).values_list(
                "department_id", "parent__department_id"
            )
        )
        for d in planned:
            expected_parent = code_to_id[d.parent_code] if d.parent_code else None
            if d.id not in actual_parents or actual_parents[d.id] != expected_parent:
                self.collector.error("department_parent_mismatch", "部门父子关系与预期不一致", f"{d.id}:{d.name}")

    def _verify_users(self, ds: PlannedDataSource, planned: List[PlannedUser]):
        all_ids = set(DataSourceUser.objects.filter(data_source_id=ds.id).values_list("id", flat=True))
        self._compare_ids("user", ds.id, {u.id for u in planned}, all_ids)
        self._verify_user_attrs(planned, ds.id)

        if ds.is_local:
            identity_user_ids = set(
                LocalDataSourceIdentityInfo.objects.filter(data_source_id=ds.id).values_list("user_id", flat=True)
            )
            for u in planned:
                if u.id not in identity_user_ids:
                    self.collector.error(
                        "identity_info_missing", "本地用户缺少账密记录（修改数据源时会被重置密码并通知）", u.username
                    )

        code_to_id = {u.code: u.id for u in planned}
        dept_code_to_id = {d.code: d.id for d in self.plan.departments_of(ds.id)}
        expected_dept_rels = {(u.id, dept_code_to_id[c]) for u in planned for c in u.department_codes}
        actual_dept_rels = set(
            DataSourceDepartmentUserRelation.objects.filter(data_source_id=ds.id).values_list(
                "user_id", "department_id"
            )
        )
        self._compare_relations("user_department", ds.id, expected_dept_rels, actual_dept_rels)

        expected_leader_rels = {(u.id, code_to_id[c]) for u in planned for c in u.leader_codes}
        actual_leader_rels = set(
            DataSourceUserLeaderRelation.objects.filter(data_source_id=ds.id).values_list("user_id", "leader_id")
        )
        self._compare_relations("user_leader", ds.id, expected_leader_rels, actual_leader_rels)

    def _verify_user_attrs(self, planned: List[PlannedUser], data_source_id: int):
        planned_ids = [u.id for u in planned]
        exists = {u.id: u for u in DataSourceUser.objects.filter(data_source_id=data_source_id, id__in=planned_ids)}
        tenant_user_ids = dict(
            TenantUser.objects.filter(tenant_id=self.plan.tenant_id, data_source_user_id__in=planned_ids).values_list(
                "data_source_user_id", "id"
            )
        )

        for u in planned:
            user = exists.get(u.id)
            if user and (user.code, user.username) != (u.code, u.username):
                self.collector.error("user_mismatch", "用户 code / 用户名与预期不一致", f"{u.id}:{u.username}")

            if tenant_user_ids.get(u.id) != u.tenant_user_id:
                self.collector.error("tenant_user_id_mismatch", "bk_username 与 v2 不一致", f"{u.id}:{u.username}")

    def _compare_ids(self, obj_type: str, ds_id: int, expected: Set[int], actual: Set[int]):
        for obj_id in sorted(expected - actual):
            self.collector.error(f"{obj_type}_missing", f"v3 中缺少该{obj_type}（v2 ID）", f"{ds_id}:{obj_id}")
        for obj_id in sorted(actual - expected):
            self.collector.error(f"{obj_type}_unexpected", f"v3 中存在 v2 没有的{obj_type}", f"{ds_id}:{obj_id}")

    def _compare_relations(
        self, rel_type: str, ds_id: int, expected: Set[Tuple[int, int]], actual: Set[Tuple[int, int]]
    ):
        for rel in sorted(expected - actual):
            self.collector.error(f"{rel_type}_relation_missing", f"缺少 {rel_type} 关系", f"{ds_id}:{rel}")
        for rel in sorted(actual - expected):
            self.collector.error(f"{rel_type}_relation_unexpected", f"多出 {rel_type} 关系", f"{ds_id}:{rel}")


@dataclass
class TakeoverResult:
    """切换后首次同步的影响预估（code 未对齐的数据会被删除重建，导致 ID 变化）"""

    data_source_id: int
    matched_users: int = 0
    users_to_create: List[str] = field(default_factory=list)
    users_to_delete: List[str] = field(default_factory=list)
    matched_departments: int = 0
    departments_to_create: List[str] = field(default_factory=list)
    departments_to_delete: List[str] = field(default_factory=list)

    @property
    def is_safe(self) -> bool:
        return not (self.users_to_delete or self.departments_to_delete)


class TakeoverChecker:
    """使用数据源当前的插件配置拉取一次数据（只读），预估切换后首次同步会删除 / 新建哪些已迁移的数据"""

    def __init__(self, data_source: DataSource):
        self.data_source = data_source

    def check(self) -> TakeoverResult:
        if self.data_source.is_local:
            raise ValueError("local data source is taken over by excel import, whose codes are aligned by migration")

        plugin_cls = get_plugin_cls(self.data_source.plugin_id)
        plugin = plugin_cls(self.data_source.get_plugin_cfg(), TaskLogger())  # type: ignore[call-arg]

        raw_dept_codes = {d.code: d.name for d in plugin.fetch_departments()}
        raw_user_codes = {u.code: u.properties.get("username", u.code) for u in plugin.fetch_users()}

        dept_codes = dict(
            DataSourceDepartment.objects.filter(data_source=self.data_source).values_list("code", "name")
        )
        user_codes = dict(DataSourceUser.objects.filter(data_source=self.data_source).values_list("code", "username"))

        return TakeoverResult(
            data_source_id=self.data_source.id,
            matched_users=len(raw_user_codes.keys() & user_codes.keys()),
            users_to_create=self._diff(raw_user_codes, user_codes),
            users_to_delete=self._diff(user_codes, raw_user_codes),
            matched_departments=len(raw_dept_codes.keys() & dept_codes.keys()),
            departments_to_create=self._diff(raw_dept_codes, dept_codes),
            departments_to_delete=self._diff(dept_codes, raw_dept_codes),
        )

    @staticmethod
    def _diff(source: Dict[str, str], target: Dict[str, str]) -> List[str]:
        return sorted(f"{source[code]} ({code})" for code in source.keys() - target.keys())
