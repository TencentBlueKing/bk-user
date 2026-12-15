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

from django.conf import settings
from django.core.management import BaseCommand, CommandError

from bkuser.apps.data_source.constants import DataSourceTypeEnum
from bkuser.apps.tenant.constants import BuiltInTenantIDEnum
from bkuser.apps.tenant.models import Tenant, TenantManager, TenantUser


class Command(BaseCommand):
    """
    指定本租户实名用户为租户管理员
    $ python manage.py add_tenant_manager --tenant_id <tenant_id> --username <username>
    """

    help = "Add a real user as a tenant manager"

    def add_arguments(self, parser):
        parser.add_argument(
            "--tenant_id",
            type=str,
            help="Tenant ID (required in multi-tenant mode, ignored in single-tenant mode)",
        )
        parser.add_argument(
            "--username",
            type=str,
            required=True,
            help="Real user username",
        )

    def _get_tenant_id(self, tenant_id: str | None) -> str:
        if not settings.ENABLE_MULTI_TENANT_MODE:
            if tenant_id and tenant_id != BuiltInTenantIDEnum.DEFAULT:
                self.stderr.write(f"tenant_id [{tenant_id}] is ignored in single-tenant mode, use default tenant")
            return BuiltInTenantIDEnum.DEFAULT

        if not tenant_id:
            raise CommandError("the tenant_id is required when multi-tenant mode enabled")

        return tenant_id

    @staticmethod
    def _get_real_tenant_user(tenant_id: str, username: str) -> TenantUser:
        if not Tenant.objects.filter(id=tenant_id).exists():
            raise CommandError(f"tenant [{tenant_id}] does not exist")

        tenant_user = TenantUser.objects.filter(
            tenant_id=tenant_id,
            data_source__type=DataSourceTypeEnum.REAL,
            data_source__owner_tenant_id=tenant_id,
            data_source_user__username=username,
        ).first()

        if not tenant_user:
            raise CommandError(f"real user [{username}] does not exist in tenant [{tenant_id}]")

        return tenant_user

    def handle(self, *args, **options):
        username = options["username"]
        if not username:
            raise CommandError("username is required")

        tenant_id = self._get_tenant_id(options.get("tenant_id"))
        tenant_user = self._get_real_tenant_user(tenant_id, username)

        _, created = TenantManager.objects.get_or_create(
            tenant_id=tenant_id,
            tenant_user=tenant_user,
        )

        if created:
            self.stdout.write(
                f"added user [{username}](id={tenant_user.id}) as manager of tenant [{tenant_id}] successfully"
            )
        else:
            self.stdout.write(
                f"user [{username}](id={tenant_user.id}) is already a manager of tenant [{tenant_id}], skip..."
            )
