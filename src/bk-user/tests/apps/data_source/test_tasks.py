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

from unittest import mock

import pytest
from bkuser.apps.data_source.models import DataSourceUser
from bkuser.apps.data_source.tasks import migrate_user_extras_with_mapping

pytestmark = pytest.mark.django_db


class TestMigrateUserExtrasWithMapping:
    def test_migrate_enum_skips_empty_and_unmatched_users(self, random_tenant, bare_local_data_source):
        matched = DataSourceUser.objects.create(
            data_source=bare_local_data_source, username="u1", full_name="用户1", extras={"gender": "other"}
        )
        unmatched = DataSourceUser.objects.create(
            data_source=bare_local_data_source, username="u2", full_name="用户2", extras={"gender": "male"}
        )
        empty_str = DataSourceUser.objects.create(
            data_source=bare_local_data_source, username="u3", full_name="用户3", extras={"gender": ""}
        )
        empty_none = DataSourceUser.objects.create(
            data_source=bare_local_data_source, username="u4", full_name="用户4", extras={"gender": None}
        )

        with mock.patch.object(
            DataSourceUser.objects, "bulk_update", wraps=DataSourceUser.objects.bulk_update
        ) as bulk_update_spy:
            migrate_user_extras_with_mapping(random_tenant.id, "gender", {"other": "female"})

        bulk_update_spy.assert_called_once()
        updated_users = bulk_update_spy.call_args.args[0]
        assert [u.id for u in updated_users] == [matched.id]

        for user in (matched, unmatched, empty_str, empty_none):
            user.refresh_from_db()

        assert matched.extras["gender"] == "female"
        assert unmatched.extras["gender"] == "male"
        assert empty_str.extras["gender"] == ""
        assert empty_none.extras["gender"] is None

    def test_migrate_multi_enum_deduplicates_and_skips_unmatched(self, random_tenant, bare_local_data_source):
        matched = DataSourceUser.objects.create(
            data_source=bare_local_data_source,
            username="u1",
            full_name="用户1",
            extras={"hobbies": ["old", "target", "keep"]},
        )
        unmatched = DataSourceUser.objects.create(
            data_source=bare_local_data_source, username="u2", full_name="用户2", extras={"hobbies": ["keep"]}
        )
        empty_list = DataSourceUser.objects.create(
            data_source=bare_local_data_source, username="u3", full_name="用户3", extras={"hobbies": []}
        )

        with mock.patch.object(
            DataSourceUser.objects, "bulk_update", wraps=DataSourceUser.objects.bulk_update
        ) as bulk_update_spy:
            migrate_user_extras_with_mapping(random_tenant.id, "hobbies", {"old": "target"})

        bulk_update_spy.assert_called_once()
        updated_users = bulk_update_spy.call_args.args[0]
        assert [u.id for u in updated_users] == [matched.id]

        matched.refresh_from_db()
        unmatched.refresh_from_db()
        empty_list.refresh_from_db()
        assert matched.extras["hobbies"] == ["target", "keep"]
        assert unmatched.extras["hobbies"] == ["keep"]
        assert empty_list.extras["hobbies"] == []

    def test_no_bulk_update_when_nothing_matched(self, random_tenant, bare_local_data_source):
        DataSourceUser.objects.create(
            data_source=bare_local_data_source, username="u1", full_name="用户1", extras={"gender": ""}
        )
        DataSourceUser.objects.create(
            data_source=bare_local_data_source, username="u2", full_name="用户2", extras={"gender": "male"}
        )

        with mock.patch.object(DataSourceUser.objects, "bulk_update") as bulk_update_mock:
            migrate_user_extras_with_mapping(random_tenant.id, "gender", {"other": "female"})
            migrate_user_extras_with_mapping(random_tenant.id, "gender", {})

        bulk_update_mock.assert_not_called()
