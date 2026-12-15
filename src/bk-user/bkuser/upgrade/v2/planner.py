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
from collections import Counter, defaultdict
from typing import Any, Dict, List, Set, Tuple

import phonenumbers
from django.conf import settings
from pydantic import BaseModel

from bkuser.apps.tenant.constants import BuiltInTenantIDEnum, TenantUserStatus, UserFieldDataType
from bkuser.common.constants import PERMANENT_TIME, TIME_ZONE_CHOICES, BkLanguageEnum
from bkuser.plugins.local.utils import gen_dept_code
from bkuser.upgrade.v2.constants import (
    CATEGORY_TYPE_TO_PLUGIN_ID,
    DYNAMIC_FIELD_TYPE_TO_DATA_TYPE,
    PROFILE_STATUS_TO_TENANT_USER_STATUS,
    V2_POSITION_FIELD_NAME,
    PasswordExpireFallback,
)
from bkuser.upgrade.v2.models import V2Category, V2Dataset, V2Department, V2DynamicField, V2Profile
from bkuser.upgrade.v2.password_settings import LocalPluginConfigBuilder
from bkuser.upgrade.v2.plans import (
    IssueCollector,
    MigrationPlan,
    PlannedCustomField,
    PlannedDataSource,
    PlannedDepartment,
    PlannedUser,
)
from bkuser.upgrade.v2.prechecks import run_prechecks
from bkuser.upgrade.v2.username_suffix import UsernameSuffixAllocator

# 密码"立即过期"时使用的固定时间点：需保证重复执行迁移结果一致，
# 且不能落在 v3 "昨天过期"的通知窗口内（否则迁移次日会批量发送密码过期通知）
PASSWORD_EXPIRED_IMMEDIATELY_AT = datetime.datetime(1970, 1, 1, tzinfo=datetime.timezone.utc)

_VALID_TIME_ZONES = {tz for tz, _ in TIME_ZONE_CHOICES}
_DEFAULT_TIME_ZONE = "Asia/Shanghai"


class PlanOptions(BaseModel):
    """迁移计划选项"""

    tenant_id: str = BuiltInTenantIDEnum.DEFAULT
    # 不迁移的 v2 目录
    exclude_category_ids: Set[int] = set()
    # 用户指定的非默认目录用户名后缀：{目录 ID: 后缀}
    username_suffixes: Dict[int, str] = {}
    # v3 中已创建的数据源的用户名后缀（创建后不可修改）：{数据源 ID: 后缀}
    locked_username_suffixes: Dict[int, str] = {}
    password_expire_fallback: PasswordExpireFallback = PasswordExpireFallback.IMMEDIATELY


class MigrationPlanner:
    """将 v2 源数据映射为 v3 迁移计划

    映射原则：
    1. 对外可见的 ID 保持不变：目录 ID -> 数据源 ID，用户 ID -> 数据源用户 ID，部门 ID -> 数据源 / 租户部门 ID
    2. bk_username 保持不变：默认目录为 username，其他目录为 username@domain
    3. 非默认目录的数据源用户名为 原始用户名 + 后缀，以满足 v3 同租户内用户名唯一的约束
    4. code 与目标插件的生成规则一致，保证切换后 v3 的同步 / 导入能够接管已迁移的数据，而不是删除重建
    """

    def __init__(self, dataset: V2Dataset, options: PlanOptions, builtin_field_names: Set[str]):
        self.dataset = dataset
        self.options = options
        self.builtin_field_names = builtin_field_names
        self.collector = IssueCollector()

    def plan(self) -> MigrationPlan:
        data_sources = self._plan_data_sources()
        data_source_map = {ds.id: ds for ds in data_sources}
        self._allocate_username_suffixes(data_sources)

        custom_fields = self._plan_custom_fields()
        departments = self._plan_departments(data_source_map)
        users = self._plan_users(data_source_map, custom_fields)
        self._plan_user_relations(users, departments)
        self._downgrade_violated_unique_fields(custom_fields, users)

        plan = MigrationPlan(
            tenant_id=self.options.tenant_id,
            data_sources=data_sources,
            custom_fields=custom_fields,
            departments=departments,
            users=users,
            max_v2_category_id=self.dataset.max_category_id,
            max_v2_profile_id=self.dataset.max_profile_id,
            max_v2_department_id=self.dataset.max_department_id,
        )
        run_prechecks(plan, self.collector)
        plan.issues = self.collector.issues
        return plan

    # ---------------------------------------- 数据源 ----------------------------------------

    def _plan_data_sources(self) -> List[PlannedDataSource]:
        data_sources: List[PlannedDataSource] = []
        used_names: Set[str] = set()

        for category in sorted(self.dataset.categories, key=lambda c: c.id):
            sample = f"{category.id}:{category.display_name}"
            if category.id in self.options.exclude_category_ids:
                self.collector.info("category_excluded", "目录已被指定排除，不迁移", sample)
                continue

            if not category.is_active:
                self.collector.info("category_inactive", "目录未启用或已删除，不迁移", sample)
                continue

            plugin_id = CATEGORY_TYPE_TO_PLUGIN_ID.get(category.type)
            if not plugin_id:
                self.collector.error(
                    "category_plugin_unsupported",
                    "目录类型在 v3 中没有对应的数据源插件，需先实现插件，或通过 --exclude-category-id 排除",
                    f"{sample} (type: {category.type})",
                )
                continue

            if not category.default and not category.domain:
                self.collector.error(
                    "category_domain_missing", "非默认目录缺少登录域，无法生成 username@domain 格式的用户 ID", sample
                )
                continue

            name = self._gen_data_source_name(category, used_names)
            used_names.add(name)

            if plugin_id != CATEGORY_TYPE_TO_PLUGIN_ID["local"]:
                self.collector.warning(
                    "data_source_need_reconfigure",
                    "非本地数据源的连接 / 同步配置不会迁移，需在 v3 页面重新配置，开启同步前务必执行 takeover_check",
                    sample,
                )

            data_sources.append(
                PlannedDataSource(
                    id=category.id,
                    name=name,
                    plugin_id=plugin_id,
                    v2_type=category.type,
                    domain=category.domain,
                    is_default=category.default,
                    local_plugin_config=(
                        LocalPluginConfigBuilder(self.dataset.settings_of(category.id), self.collector, sample).build()
                        if plugin_id == CATEGORY_TYPE_TO_PLUGIN_ID["local"]
                        else {}
                    ),
                )
            )

        default_data_sources = [ds for ds in data_sources if ds.is_default]
        if len(default_data_sources) != 1:
            self.collector.error(
                "default_category_invalid",
                f"可迁移的默认目录数量必须为 1，当前为 {len(default_data_sources)}（默认目录不能被排除）",
            )

        domain_counter = Counter(ds.domain for ds in data_sources if ds.domain)
        for domain, cnt in domain_counter.items():
            if cnt > 1:
                self.collector.error("category_domain_duplicated", "多个目录使用了相同的登录域", domain)

        return data_sources

    def _allocate_username_suffixes(self, data_sources: List[PlannedDataSource]) -> None:
        ds_ids = {ds.id for ds in data_sources}
        raw_usernames: Dict[int, List[str]] = defaultdict(list)
        for p in self.dataset.profiles:
            if p.is_active and p.category_id in ds_ids:
                raw_usernames[p.category_id].append(p.username)

        UsernameSuffixAllocator(
            data_sources,
            raw_usernames,
            locked_suffixes=self.options.locked_username_suffixes,
            specified_suffixes=self.options.username_suffixes,
            collector=self.collector,
        ).allocate()

    def _gen_data_source_name(self, category: V2Category, used_names: Set[str]) -> str:
        name = category.display_name or category.domain or f"v2-{category.id}"
        if name in used_names:
            self.collector.warning(
                "data_source_name_duplicated", "目录名称重复，数据源名称将追加目录 ID", f"{category.id}:{name}"
            )
            name = f"{name}-{category.id}"
        return name

    # ---------------------------------------- 自定义字段 ----------------------------------------

    def _plan_custom_fields(self) -> List[PlannedCustomField]:
        fields: List[PlannedCustomField] = []

        position = next((f for f in self.dataset.dynamic_fields if f.name == V2_POSITION_FIELD_NAME), None)
        if position:
            fields.append(self._build_custom_field(position, UserFieldDataType.ENUM, display_name="职务"))

        for f in self.dataset.dynamic_fields:
            if f.builtin or not f.enabled or f.name == V2_POSITION_FIELD_NAME:
                continue

            data_type = DYNAMIC_FIELD_TYPE_TO_DATA_TYPE.get(f.type)
            if not data_type:
                self.collector.warning(
                    "custom_field_type_unsupported", "v3 不支持该类型的自定义字段，已跳过", f"{f.name} ({f.type})"
                )
                continue

            if f.name in self.builtin_field_names:
                self.collector.error("custom_field_name_conflict", "自定义字段与 v3 内置字段同名", f.name)
                continue

            if data_type in [UserFieldDataType.ENUM, UserFieldDataType.MULTI_ENUM] and not f.options:
                self.collector.warning(
                    "custom_field_options_missing", "枚举类型的自定义字段没有可选项，已跳过", f.name
                )
                continue

            fields.append(self._build_custom_field(f, data_type))

        return fields

    def _downgrade_violated_unique_fields(self, custom_fields: List[PlannedCustomField], users: List[PlannedUser]):
        """v2 并未在所有入口都校验唯一性，存量数据可能已经重复；而 v3 同步 / 导入时，
        唯一性字段在同一数据源内存在重复值（仅忽略 None，空字符串也参与比较）会导致整个任务失败，因此按非唯一字段迁移
        """
        for f in custom_fields:
            if not f.unique:
                continue

            counter = Counter(
                (u.data_source_id, str(u.extras[f.name])) for u in users if u.extras.get(f.name) is not None
            )
            duplicates = [f"{ds_id}:{f.name}={value!r}" for (ds_id, value), cnt in counter.items() if cnt > 1]
            if not duplicates:
                continue

            f.unique = False
            self.collector.warning(
                "custom_field_unique_downgraded",
                "唯一性自定义字段在同一目录内存在重复值（含多个用户为空值），将按非唯一字段迁移，"
                + "否则 v3 的同步 / 导入会因唯一性校验失败",
                f"{f.name}（{len(duplicates)} 个重复值，如 {', '.join(duplicates[:3])}）",
            )

    def _build_custom_field(
        self, f: V2DynamicField, data_type: UserFieldDataType, display_name: str = ""
    ) -> PlannedCustomField:
        field = PlannedCustomField(
            name=f.name,
            display_name=f.display_name or display_name or f.name,
            data_type=data_type,
            required=f.require,
            unique=f.unique,
            default=None,
            options=[{"id": opt_id, "value": opt_value} for opt_id, opt_value in f.options],
            # 迁移过来的枚举类型字段，选项 ID 均为 v2 中的数字 ID
            use_digit_option_id=bool(f.options),
        )
        default, ok = convert_field_value(field, f.default)
        field.default = default if ok else empty_field_value(field)
        return field

    # ---------------------------------------- 部门 ----------------------------------------

    def _plan_departments(self, data_source_map: Dict[int, PlannedDataSource]) -> List[PlannedDepartment]:
        depts = [d for d in self.dataset.departments if d.enabled and d.category_id in data_source_map]
        dept_map = {d.id: d for d in depts}

        planned: List[PlannedDepartment] = []
        for ds_id, ds_depts in self._group_by_category(depts).items():
            ds = data_source_map[ds_id]
            codes = self._gen_department_codes(ds, ds_depts, dept_map)
            for d in ds_depts:
                parent = self._get_valid_parent(d, dept_map)
                planned.append(
                    PlannedDepartment(
                        id=d.id,
                        data_source_id=ds_id,
                        code=codes[d.id],
                        name=d.name or f"v2-dept-{d.id}",
                        parent_code=codes[parent.id] if parent else None,
                        extras=d.extras,
                    )
                )
                if not d.name:
                    self.collector.warning("department_name_missing", "部门名称为空，将使用 v2-dept-{id}", str(d.id))

        return planned

    @staticmethod
    def _group_by_category(depts: List[V2Department]) -> Dict[int, List[V2Department]]:
        grouped = defaultdict(list)
        for d in sorted(depts, key=lambda d: d.id):
            grouped[d.category_id].append(d)
        return grouped

    def _get_valid_parent(self, dept: V2Department, dept_map: Dict[int, V2Department]) -> V2Department | None:
        if dept.parent_id is None:
            return None

        parent = dept_map.get(dept.parent_id)
        if parent and parent.category_id == dept.category_id:
            return parent

        self.collector.warning(
            "department_parent_missing", "父部门未启用或不在同一目录中，该部门将作为根部门", str(dept.id)
        )
        return None

    def _gen_department_codes(
        self, ds: PlannedDataSource, depts: List[V2Department], dept_map: Dict[int, V2Department]
    ) -> Dict[int, str]:
        """生成部门 code：本地数据源与 Excel 导入规则一致（组织路径的 sha256），其他数据源沿用 v2 code"""
        codes: Dict[int, str] = {}
        used_codes: Set[str] = set()

        for d in depts:
            if ds.is_local:
                path = self._get_org_path(d, dept_map)
                code = gen_dept_code(path)
                fallback = gen_dept_code(f"{path}#v2-{d.id}")
                if "/" in d.name:
                    self.collector.warning(
                        "department_name_contains_slash",
                        "部门名称包含 /，后续 Excel 导入时组织路径会被拆分，导致该部门无法被接管",
                        f"{d.id}:{d.name}",
                    )
            else:
                code = d.code
                fallback = f"v2-dept-{d.id}"
                if not code:
                    self.collector.error(
                        "department_code_missing", "非本地目录的部门缺少 code，同步时无法被接管", f"{d.id}:{d.name}"
                    )
                    code = fallback

            if code in used_codes:
                self.collector.error(
                    "department_code_duplicated",
                    "部门 code 重复（本地目录为同一父部门下存在同名部门），"
                    + "重复项将使用兜底 code，且无法被同步 / 导入接管",
                    f"{d.id}:{d.name}",
                )
                code = fallback

            used_codes.add(code)
            codes[d.id] = code

        return codes

    def _get_org_path(self, dept: V2Department, dept_map: Dict[int, V2Department]) -> str:
        """从根部门开始的组织路径，与本地数据源 Excel 中的组织路径格式一致"""
        names: List[str] = []
        visited: Set[int] = set()
        cur: V2Department | None = dept
        while cur and cur.id not in visited:
            visited.add(cur.id)
            names.append(cur.name)
            parent = dept_map.get(cur.parent_id) if cur.parent_id is not None else None
            cur = parent if parent and parent.category_id == dept.category_id else None

        return "/".join(reversed(names))

    # ---------------------------------------- 用户 ----------------------------------------

    def _plan_users(
        self, data_source_map: Dict[int, PlannedDataSource], custom_fields: List[PlannedCustomField]
    ) -> List[PlannedUser]:
        used_codes: Dict[int, Set[str]] = defaultdict(set)

        users: List[PlannedUser] = []
        for p in sorted(self.dataset.profiles, key=lambda p: p.id):
            ds = data_source_map.get(p.category_id)
            if not ds:
                continue

            if not p.is_active:
                self.collector.info("profile_inactive", "用户已被删除，不迁移", f"{p.id}:{p.username}")
                continue

            code = self._gen_user_code(ds, p, used_codes[ds.id])
            users.append(self._build_user(ds, p, code, custom_fields))

        return users

    def _gen_user_code(self, ds: PlannedDataSource, p: V2Profile, used_codes: Set[str]) -> str:
        """生成用户 code：本地数据源与 v3 规则一致为 username，其他数据源沿用 v2 code"""
        fallback = f"v2-user-{p.id}"
        if ds.is_local:
            code = p.username
        else:
            code = p.code
            if not code:
                self.collector.error(
                    "user_code_missing", "非本地目录的用户缺少 code，同步时无法被接管", f"{p.id}:{p.username}"
                )
                code = fallback

        if code.lower() in used_codes:
            self.collector.error(
                "user_code_duplicated",
                "用户 code 重复，重复项将使用兜底 code，且无法被同步接管",
                f"{p.id}:{p.username}",
            )
            code = fallback

        used_codes.add(code.lower())
        return code

    def _build_user(
        self,
        ds: PlannedDataSource,
        p: V2Profile,
        code: str,
        custom_fields: List[PlannedCustomField],
    ) -> PlannedUser:
        sample = f"{p.id}:{p.username}"

        full_name = p.display_name
        if not full_name:
            self.collector.warning("user_full_name_missing", "用户姓名为空，将使用用户名作为姓名", sample)
            full_name = p.username

        phone, phone_country_code = self._parse_phone(p, sample)

        status = PROFILE_STATUS_TO_TENANT_USER_STATUS.get(p.status)
        if status is None:
            self.collector.warning("user_status_unknown", "未知的用户状态，将视为启用", f"{sample} ({p.status})")
            status = TenantUserStatus.ENABLED
        elif p.status == "LOCKED":
            self.collector.info("user_locked", "v2 中被锁定的用户将迁移为禁用状态", sample)

        return PlannedUser(
            id=p.id,
            data_source_id=ds.id,
            code=code,
            username=p.username + ds.username_suffix,
            raw_username=p.username,
            full_name=full_name,
            email=p.email,
            phone=phone,
            phone_country_code=phone_country_code,
            logo=p.logo,
            extras=self._build_user_extras(p, custom_fields, sample),
            tenant_user_id=p.username if ds.is_default else f"{p.username}@{ds.domain}",
            status=status,
            language=self._get_language(p),
            time_zone=self._get_time_zone(p, sample),
            wx_userid=p.wx_userid,
            wx_openid=p.wx_openid,
            account_expired_at=min(p.account_expiration_date or PERMANENT_TIME, PERMANENT_TIME),
            password=p.password if ds.is_local else "",
            password_updated_at=p.password_update_time if ds.is_local else None,
            password_expired_at=self._get_password_expired_at(p) if ds.is_local else None,
        )

    def _parse_phone(self, p: V2Profile, sample: str) -> Tuple[str, str]:
        default_country_code = p.country_code or settings.DEFAULT_PHONE_COUNTRY_CODE
        if not p.telephone:
            return "", default_country_code

        if not p.telephone.startswith("+"):
            return p.telephone, default_country_code

        try:
            ret = phonenumbers.parse(p.telephone)
        except phonenumbers.NumberParseException:
            self.collector.warning("user_phone_invalid", "手机号格式不合法，将被清空", f"{sample} ({p.telephone})")
            return "", default_country_code

        return str(ret.national_number), str(ret.country_code)

    def _build_user_extras(self, p: V2Profile, custom_fields: List[PlannedCustomField], sample: str) -> Dict[str, Any]:
        extras: Dict[str, Any] = {}
        for f in custom_fields:
            raw = p.position if f.name == V2_POSITION_FIELD_NAME else p.extras.get(f.name)
            if raw is None or raw == "":
                extras[f.name] = f.default
                continue

            value, ok = convert_field_value(f, raw)
            if not ok:
                self.collector.warning(
                    "custom_field_value_invalid",
                    "自定义字段值不合法（类型不匹配或不在可选项中），将使用字段默认值",
                    f"{sample} {f.name}={raw}",
                )
                value = f.default
            extras[f.name] = value

        field_names = {f.name for f in custom_fields}
        for key in p.extras:
            if key not in field_names:
                self.collector.warning(
                    "user_extras_dropped", "用户 extras 中存在未定义（或已跳过）的自定义字段，数据将被丢弃", key
                )

        return extras

    @staticmethod
    def _get_language(p: V2Profile) -> str:
        if p.language.lower().startswith("en"):
            return BkLanguageEnum.EN
        return BkLanguageEnum.ZH_CN

    def _get_time_zone(self, p: V2Profile, sample: str) -> str:
        if p.time_zone in _VALID_TIME_ZONES:
            return p.time_zone

        if p.time_zone:
            self.collector.info(
                "user_time_zone_invalid", f"不支持的时区，将使用 {_DEFAULT_TIME_ZONE}", f"{sample} ({p.time_zone})"
            )
        return _DEFAULT_TIME_ZONE

    def _get_password_expired_at(self, p: V2Profile) -> datetime.datetime:
        if p.password_valid_days == -1:
            return PERMANENT_TIME

        if p.password_update_time and p.password_valid_days and p.password_valid_days > 0:
            return min(p.password_update_time + datetime.timedelta(days=p.password_valid_days), PERMANENT_TIME)

        self.collector.info(
            "password_expire_fallback",
            f"缺少密码更新时间或有效天数，密码过期策略按 {self.options.password_expire_fallback.value} 处理",
            f"{p.id}:{p.username}",
        )
        if self.options.password_expire_fallback == PasswordExpireFallback.PERMANENT:
            return PERMANENT_TIME
        return PASSWORD_EXPIRED_IMMEDIATELY_AT

    # ---------------------------------------- 关系 ----------------------------------------

    def _plan_user_relations(self, users: List[PlannedUser], departments: List[PlannedDepartment]):
        user_map = {u.id: u for u in users}
        self._plan_user_department_relations(user_map, {d.id: d for d in departments})
        self._plan_user_leader_relations(user_map)

        for u in users:
            u.department_codes = sorted(set(u.department_codes))
            u.leader_codes = sorted(set(u.leader_codes))

    def _plan_user_department_relations(
        self, user_map: Dict[int, PlannedUser], dept_map: Dict[int, PlannedDepartment]
    ):
        for rel in self.dataset.department_profiles:
            user = user_map.get(rel.profile_id)
            dept = dept_map.get(rel.department_id)
            if not user or not dept:
                continue

            if dept.data_source_id != user.data_source_id:
                self.collector.warning(
                    "department_relation_cross_category", "用户与部门不在同一目录中，该关系将被丢弃", user.username
                )
                continue

            user.department_codes.append(dept.code)

    def _plan_user_leader_relations(self, user_map: Dict[int, PlannedUser]):
        for leader_rel in self.dataset.leaders:
            user = user_map.get(leader_rel.profile_id)
            leader = user_map.get(leader_rel.leader_id)
            if not user or not leader or leader.id == user.id:
                continue

            if leader.data_source_id != user.data_source_id:
                self.collector.warning(
                    "leader_relation_dropped", "上级不在同一目录中，该上级关系将被丢弃", user.username
                )
                continue

            user.leader_codes.append(leader.code)


def empty_field_value(f: PlannedCustomField) -> Any:
    """字段值不可用时的兜底值"""
    if f.data_type == UserFieldDataType.NUMBER:
        return 0
    if f.data_type == UserFieldDataType.ENUM:
        return f.options[0]["id"] if f.options else ""
    if f.data_type == UserFieldDataType.MULTI_ENUM:
        return []
    return ""


def convert_field_value(f: PlannedCustomField, value: Any) -> Tuple[Any, bool]:
    """将 v2 自定义字段值转换为 v3 存储格式（与 v3 同步时写入 extras 的格式一致）

    :returns: (转换后的值, 是否转换成功)
    """
    if value is None or value == "":
        return empty_field_value(f), True

    option_ids = {opt["id"] for opt in f.options}

    if f.data_type == UserFieldDataType.NUMBER:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None, False
        return (int(number) if int(number) == number else number), True

    if f.data_type == UserFieldDataType.ENUM:
        enum_value = str(value)
        return enum_value, enum_value in option_ids

    if f.data_type == UserFieldDataType.MULTI_ENUM:
        values = value if isinstance(value, list) else str(value).split(",")
        multi_values = [str(v).strip() for v in values if str(v).strip()]
        return multi_values, set(multi_values) <= option_ids

    return str(value), True
