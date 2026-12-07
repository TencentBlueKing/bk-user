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
import json
from dataclasses import asdict
from typing import Dict, List

from django.conf import settings
from django.core.management import BaseCommand, CommandError

from bkuser.apps.data_source.constants import DataSourceTypeEnum
from bkuser.apps.data_source.models import DataSource, DataSourceUsernameGenerateConfig
from bkuser.apps.tenant.models import Tenant, UserBuiltinField
from bkuser.upgrade.v2.constants import DEFAULT_RESERVE_ID_GAP, IssueLevel, PasswordExpireFallback
from bkuser.upgrade.v2.planner import MigrationPlanner, PlanOptions
from bkuser.upgrade.v2.plans import Issue, MigrationPlan
from bkuser.upgrade.v2.readers import V2DatasetReader
from bkuser.upgrade.v2.verifier import MigrationVerifier, TakeoverChecker
from bkuser.upgrade.v2.writer import MigrationConflictError, MigrationTakenOverError, MigrationWriter


class Command(BaseCommand):
    """
    将 v2.5.x 用户管理数据迁移到 v3（单租户模式，所有目录迁移为默认租户下的数据源，保留全部对外 ID）

    $ python manage.py upgrade_from_v2 precheck          # 只读：扫描 v2 数据并输出风险报告
    $ python manage.py upgrade_from_v2 plan              # 只读：输出迁移计划统计
    $ python manage.py upgrade_from_v2 apply             # 幂等写入 v3，可重复执行以增量追平 v2
    $ python manage.py upgrade_from_v2 verify            # 只读：对账 v3 数据与迁移计划
    $ python manage.py upgrade_from_v2 takeover_check --data-source-id 2  # 只读：预演切换后首次同步的影响
    """

    help = "Migrate data from bk-user v2.5.x to v3"

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["precheck", "plan", "apply", "verify", "takeover_check"])
        parser.add_argument(
            "--exclude-category-id",
            dest="exclude_category_ids",
            type=int,
            action="append",
            default=[],
            help="v2 category id not to migrate, can be specified multiple times",
        )
        parser.add_argument(
            "--username-suffix",
            dest="username_suffixes",
            action="append",
            default=[],
            help="username suffix of non-default category, format: <category_id>=<suffix>, "
            + "can be specified multiple times (default: suggested by the category domain)",
        )
        parser.add_argument(
            "--password-expire-fallback",
            choices=PasswordExpireFallback.get_values(),
            default=PasswordExpireFallback.IMMEDIATELY.value,
            help="password expire strategy when v2 password update time or valid days is missing",
        )
        parser.add_argument(
            "--reserve-id-gap",
            type=int,
            default=DEFAULT_RESERVE_ID_GAP,
            help="extra auto increment ids reserved above v2 max id for data created in v2 during parallel run",
        )
        parser.add_argument("--force", action="store_true", help="apply even if precheck has errors")
        parser.add_argument("--data-source-id", type=int, help="data source id for takeover_check")
        parser.add_argument("--report-file", default="", help="write issues as json into the file")

    def handle(self, *args, **options):
        if settings.ENABLE_MULTI_TENANT_MODE:
            raise CommandError("upgrade from v2 only supports single tenant mode (ENABLE_MULTI_TENANT_MODE=false)")

        action = options["action"]
        if action == "takeover_check":
            self._takeover_check(options["data_source_id"])
            return

        plan = self._build_plan(options)

        if action == "precheck":
            self._precheck(plan, options)
        elif action == "plan":
            self._print_plan(plan)
        elif action == "apply":
            self._apply(plan, options)
        elif action == "verify":
            self._verify(plan, options)

    def _build_plan(self, options) -> MigrationPlan:
        if settings.BK_USER_V2_DB_ALIAS not in settings.DATABASES:
            raise CommandError("v2 database is not configured, please set BK_USER_V2_MYSQL_* env vars")

        self.stdout.write("reading v2 data...")
        dataset = V2DatasetReader(settings.BK_USER_V2_DB_ALIAS).read()
        self.stdout.write(
            f"v2 data: {len(dataset.categories)} categories, {len(dataset.profiles)} profiles, "
            + f"{len(dataset.departments)} departments"
        )

        plan_options = PlanOptions(
            exclude_category_ids=set(options["exclude_category_ids"]),
            username_suffixes=self._parse_username_suffixes(options["username_suffixes"]),
            locked_username_suffixes=self._get_locked_username_suffixes(),
            password_expire_fallback=PasswordExpireFallback(options["password_expire_fallback"]),
        )
        builtin_field_names = set(UserBuiltinField.objects.values_list("name", flat=True))
        return MigrationPlanner(dataset, plan_options, builtin_field_names).plan()

    @staticmethod
    def _parse_username_suffixes(values: List[str]) -> Dict[int, str]:
        suffixes = {}
        for value in values:
            category_id, sep, suffix = value.partition("=")
            if not (sep and category_id.isdigit() and suffix):
                raise CommandError(f"invalid --username-suffix: {value}, expected format: <category_id>=<suffix>")
            suffixes[int(category_id)] = suffix
        return suffixes

    @staticmethod
    def _get_locked_username_suffixes() -> Dict[int, str]:
        """已创建的数据源，其用户名后缀不可修改（未配置后缀即为空字符串）"""
        suffixes = dict(
            DataSourceUsernameGenerateConfig.objects.filter(data_source__type=DataSourceTypeEnum.REAL).values_list(
                "data_source_id", "suffix"
            )
        )
        return {
            ds_id: suffixes.get(ds_id, "")
            for ds_id in DataSource.objects.filter(type=DataSourceTypeEnum.REAL).values_list("id", flat=True)
        }

    def _precheck(self, plan: MigrationPlan, options):
        self._print_plan(plan)
        issues = list(plan.issues)

        # 租户已初始化时，额外检查 v3 中已有数据是否会与迁移数据的 ID 冲突
        if Tenant.objects.filter(id=plan.tenant_id).exists():
            conflicts = MigrationWriter(plan).find_conflicts()
            issues += [
                Issue(level=IssueLevel.ERROR, code="v3_id_conflict", message=c, count=1) for c in conflicts[:20]
            ]

        self._print_issues(issues, options["report_file"])

    def _apply(self, plan: MigrationPlan, options):
        self._print_plan(plan)
        if plan.has_error and not options["force"]:
            self._print_issues(plan.issues, options["report_file"])
            raise CommandError("precheck has errors, fix them first or use --force to accept the risks")

        writer = MigrationWriter(plan, reserve_id_gap=options["reserve_id_gap"])
        try:
            writer.apply(force=options["force"])
        except (MigrationConflictError, MigrationTakenOverError) as e:
            raise CommandError(str(e))

        for log in writer.logs:
            self.stdout.write(log)
        self.stdout.write(self.style.SUCCESS("migration applied, run `verify` to check the result"))

    def _verify(self, plan: MigrationPlan, options):
        issues = MigrationVerifier(plan).verify()
        self._print_issues(issues, options["report_file"])
        if issues:
            raise CommandError(f"verify failed with {len(issues)} kinds of issues")

        self.stdout.write(self.style.SUCCESS("verify passed, v3 data is consistent with v2"))

    def _takeover_check(self, data_source_id: int | None):
        data_source = DataSource.objects.filter(id=data_source_id).first()
        if not data_source:
            raise CommandError(f"data source {data_source_id} not found")

        try:
            result = TakeoverChecker(data_source).check()
        except ValueError as e:
            raise CommandError(str(e))

        self.stdout.write(json.dumps(asdict(result), ensure_ascii=False, indent=2))
        if not result.is_safe:
            raise CommandError(
                "first sync will DELETE migrated data (their ids will change), "
                + "check the plugin config (e.g. ldap uuid_attribute) before enabling sync"
            )
        self.stdout.write(self.style.SUCCESS("takeover check passed, the first sync will only update migrated data"))

    def _print_plan(self, plan: MigrationPlan):
        self.stdout.write("migration plan:")
        for ds in plan.data_sources:
            self.stdout.write(
                f"  data source {ds.id} [{ds.name}] plugin={ds.plugin_id} domain={ds.domain} "
                + f"username_suffix={ds.username_suffix or '-'} "
                + f"departments={len(plan.departments_of(ds.id))} users={len(plan.users_of(ds.id))}"
            )
        self.stdout.write(f"  custom fields: {[f.name for f in plan.custom_fields]}")

    def _print_issues(self, issues: List[Issue], report_file: str):
        styles = {
            IssueLevel.ERROR: self.style.ERROR,
            IssueLevel.WARNING: self.style.WARNING,
            IssueLevel.INFO: self.style.NOTICE,
        }
        for issue in issues:
            self.stdout.write(
                styles[issue.level](f"[{issue.level.value}] {issue.code} x{issue.count}: {issue.message}")
            )
            if issue.samples:
                self.stdout.write(f"    samples: {', '.join(issue.samples)}")

        counter = {level: sum(1 for i in issues if i.level == level) for level in IssueLevel}
        self.stdout.write(
            f"issues: {counter[IssueLevel.ERROR]} errors, {counter[IssueLevel.WARNING]} warnings, "
            + f"{counter[IssueLevel.INFO]} infos"
        )

        if report_file:
            with open(report_file, "w", encoding="utf-8") as fh:
                json.dump([asdict(i) for i in issues], fh, ensure_ascii=False, indent=2, default=str)
            self.stdout.write(f"report written into {report_file}")
