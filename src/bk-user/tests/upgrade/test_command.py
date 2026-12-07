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
from io import StringIO

import pytest
from bkuser.apps.tenant.models import TenantUser
from bkuser.upgrade.v2.writer import MigrationWriter
from django.conf import settings
from django.core.management import CommandError, call_command

from tests.upgrade.conftest import LDAP_CATEGORY_ID, _profile, build_v2_dataset

pytestmark = pytest.mark.django_db


@pytest.fixture
def v2_dataset(monkeypatch):
    dataset = build_v2_dataset()
    monkeypatch.setitem(settings.DATABASES, settings.BK_USER_V2_DB_ALIAS, {})
    monkeypatch.setattr(
        "bkuser.upgrade.management.commands.upgrade_from_v2.V2DatasetReader.read", lambda self: dataset
    )
    monkeypatch.setattr(MigrationWriter, "_reserve_auto_increment", lambda self: None)
    return dataset


def _call(*args) -> str:
    out = StringIO()
    call_command("upgrade_from_v2", *args, stdout=out)
    return out.getvalue()


def test_require_v2_database():
    with pytest.raises(CommandError, match="v2 database is not configured"):
        call_command("upgrade_from_v2", "precheck")


def test_precheck_with_report(v2_dataset, tmp_path):
    report_file = tmp_path / "report.json"
    output = _call("precheck", "--report-file", str(report_file))

    assert "issues: 0 errors" in output
    codes = {i["code"] for i in json.loads(report_file.read_text())}
    assert {"password_missing", "data_source_need_reconfigure"} <= codes


def test_apply_and_verify(v2_dataset):
    assert "migration applied" in _call("apply")
    assert TenantUser.objects.filter(id="ldapuser1@ldap.corp").exists()
    assert "verify passed" in _call("verify")


def test_apply_refused_when_precheck_failed(v2_dataset):
    # 非本地目录的用户缺少 code，同步时无法被接管
    v2_dataset.profiles.append(_profile(900113, LDAP_CATEGORY_ID, "wangwu", code=""))

    with pytest.raises(CommandError, match="precheck has errors"):
        _call("apply")

    assert not TenantUser.objects.filter(id="zhangsan").exists()


def test_verify_failed_before_apply(v2_dataset):
    with pytest.raises(CommandError, match="verify failed"):
        _call("verify")
