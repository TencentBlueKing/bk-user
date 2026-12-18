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

import pytest
from bkuser.apps.tenant.models import TenantUser
from django.urls import reverse
from rest_framework import status

pytestmark = pytest.mark.django_db


class TestOpenV2ProfilePosition:
    @pytest.mark.parametrize(
        ("position_val", "expected"),
        [
            ("", 0),
            (None, 0),
            ("丙二", 0),
            (0, 0),
            (2, 2),
            ("3", 3),
        ],
    )
    def test_list_and_retrieve_profile_with_various_position_values(
        self, api_client, local_data_source, position_val, expected
    ):
        tenant_user = (
            TenantUser.objects.filter(data_source=local_data_source).select_related("data_source_user").first()
        )
        assert tenant_user is not None

        ds_user = tenant_user.data_source_user
        ds_user.extras["position"] = position_val
        ds_user.save(update_fields=["extras"])

        list_resp = api_client.get(
            reverse("open_v2.list_profiles"),
            data={"lookup_field": "username", "exact_lookups": tenant_user.id, "fields": "username,position"},
        )
        assert list_resp.status_code == status.HTTP_200_OK
        assert list_resp.data["results"][0]["position"] == expected

        retrieve_resp = api_client.get(
            reverse("open_v2.retrieve_profile", kwargs={"lookup_value": tenant_user.id}),
            data={"fields": "username,position"},
        )
        assert retrieve_resp.status_code == status.HTTP_200_OK
        assert retrieve_resp.data["position"] == expected
