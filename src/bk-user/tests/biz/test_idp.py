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
from bkuser.apps.data_source.constants import DataSourceUsernameGenerateRule
from bkuser.apps.data_source.models import DataSourceUsernameGenerateConfig
from bkuser.apps.idp.data_models import DataSourceMatchRule, FieldCompareRule
from bkuser.apps.idp.models import Idp
from bkuser.apps.tenant.constants import TenantUserIdRuleEnum
from bkuser.apps.tenant.models import TenantUserIDGenerateConfig
from bkuser.biz.idp import AuthenticationMatcher, LocalLoginNameResolver
from django.db.models import Q

pytestmark = pytest.mark.django_db


class TestAuthenticationMatcher:
    @pytest.fixture(autouse=True)
    def _initialize(self, default_tenant, tenant_user_custom_fields):
        # 初始化IDP
        default_idp = Idp.objects.filter(owner_tenant_id=default_tenant.id).first()
        assert default_idp is not None

        self.matcher = AuthenticationMatcher(default_idp.id)

    @pytest.mark.parametrize(
        ("field", "excepted_filter_key"),
        [
            ("id", "id"),
            ("username", "username"),
            ("full_name", "full_name"),
            ("phone_country_code", "phone_country_code"),
            ("phone", "phone"),
            ("email", "email"),
            ("age", "extras__age"),
            ("gender", "extras__gender"),
            ("region", "extras__region"),
            ("sport_hobby", "extras__sport_hobby__contains"),
            ("other_not_found", None),
        ],
    )
    def test_build_field_filter_key(self, field, excepted_filter_key):
        assert self.matcher._build_field_filter_key(field) == excepted_filter_key

    @pytest.mark.parametrize(
        ("source_data", "excepted_queryset"),
        [
            # valid
            (
                {"user_id": "test_username", "phone": "1234567890123"},
                (Q(data_source_id=1) & Q(username="test_username") & Q(phone="1234567890123")),
            ),
            (
                {"user_id": "test_username", "phone": "1234567890123", "email": "111@qq.com"},
                (Q(data_source_id=1) & Q(username="test_username") & Q(phone="1234567890123")),
            ),
            # invalid
            (
                {"user_id": "test_username"},
                None,
            ),
        ],
    )
    def test_convert_one_rule_to_queryset_filter_for_source_data(self, source_data, excepted_queryset):
        data_source_match_rule = DataSourceMatchRule(
            data_source_id=1,
            field_compare_rules=[
                FieldCompareRule(source_field="user_id", target_field="username"),
                FieldCompareRule(source_field="phone", target_field="phone"),
            ],
        )
        queryset = self.matcher._convert_one_rule_to_queryset_filter(data_source_match_rule, source_data)

        assert queryset == excepted_queryset

    @pytest.mark.parametrize(
        ("rule", "excepted_queryset"),
        [
            # No field compare rule
            (
                DataSourceMatchRule(data_source_id=1, field_compare_rules=[]),
                None,
            ),
            # one field compare rule
            (
                DataSourceMatchRule(
                    data_source_id=1,
                    field_compare_rules=[FieldCompareRule(source_field="user_id", target_field="username")],
                ),
                (Q(data_source_id=1) & Q(username="test_username")),
            ),
            # Mult field compare rule
            (
                DataSourceMatchRule(
                    data_source_id=1,
                    field_compare_rules=[
                        FieldCompareRule(source_field="user_id", target_field="username"),
                        FieldCompareRule(source_field="phone", target_field="phone"),
                        FieldCompareRule(source_field="email", target_field="region"),
                    ],
                ),
                (
                    Q(data_source_id=1)
                    & Q(username="test_username")
                    & Q(phone="1234567890123")
                    & Q(extras__region="111@qq.com")
                ),
            ),
            # ID Field Compare rule
            (
                DataSourceMatchRule(
                    data_source_id=1,
                    field_compare_rules=[FieldCompareRule(source_field="id", target_field="id")],
                ),
                (Q(data_source_id=1) & Q(id=100)),
            ),
            (
                DataSourceMatchRule(
                    data_source_id=1,
                    field_compare_rules=[FieldCompareRule(source_field="user_id", target_field="id")],
                ),
                (Q(data_source_id=1) & Q(id="test_username")),
            ),
        ],
    )
    def test_convert_one_rule_to_queryset_filter_for_rule(self, rule, excepted_queryset):
        source_data = {"id": 100, "user_id": "test_username", "phone": "1234567890123", "email": "111@qq.com"}

        queryset = self.matcher._convert_one_rule_to_queryset_filter(rule, source_data)

        assert queryset == excepted_queryset


class TestLocalLoginNameResolver:
    @pytest.mark.parametrize("username", ["zhangsan", "zhangsan@unknown.corp", "zhangsan@", "@corp"])
    def test_unmatched_returns_original_input(self, bare_local_data_source, username):
        data_source_ids = [bare_local_data_source.id]
        assert LocalLoginNameResolver.resolve(data_source_ids, username) == (data_source_ids, username)

    def test_resolve(self, random_tenant, bare_local_data_source):
        DataSourceUsernameGenerateConfig.objects.create(
            data_source=bare_local_data_source, rule=DataSourceUsernameGenerateRule.ADD_AFFIX, suffix="_ldap.corp"
        )
        TenantUserIDGenerateConfig.objects.create(
            data_source=bare_local_data_source,
            target_tenant=random_tenant,
            rule=TenantUserIdRuleEnum.RAW_USERNAME_WITH_DOMAIN,
            domain="ldap.corp",
        )
        ds_id = bare_local_data_source.id
        assert LocalLoginNameResolver.resolve([ds_id], "zhangsan@ldap.corp") == ([ds_id], "zhangsan_ldap.corp")

    def test_ignore_non_v2_rule(self, random_tenant, bare_local_data_source):
        TenantUserIDGenerateConfig.objects.create(
            data_source=bare_local_data_source,
            target_tenant=random_tenant,
            rule=TenantUserIdRuleEnum.USERNAME_WITH_DOMAIN,
            domain="corp",
        )
        data_source_ids = [bare_local_data_source.id]
        assert LocalLoginNameResolver.resolve(data_source_ids, "zhangsan@corp") == (data_source_ids, "zhangsan@corp")

    def test_domain_out_of_data_sources(self, random_tenant, bare_local_data_source, bare_local_data_source_b):
        TenantUserIDGenerateConfig.objects.create(
            data_source=bare_local_data_source,
            target_tenant=random_tenant,
            rule=TenantUserIdRuleEnum.RAW_USERNAME_WITH_DOMAIN,
            domain="corp",
        )
        data_source_ids = [bare_local_data_source_b.id]
        assert LocalLoginNameResolver.resolve(data_source_ids, "zhangsan@corp") == (data_source_ids, "zhangsan@corp")
