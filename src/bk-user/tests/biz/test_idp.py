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
from bkuser.apps.data_source.models import (
    DataSource,
    DataSourceUser,
    DataSourceUsernameGenerateConfig,
    LocalDataSourceIdentityInfo,
)
from bkuser.apps.idp.data_models import DataSourceMatchRule, FieldCompareRule
from bkuser.apps.idp.models import Idp
from bkuser.apps.tenant.constants import TenantUserIdRuleEnum
from bkuser.apps.tenant.models import TenantUserIDGenerateConfig
from bkuser.biz.idp import AuthenticationMatcher, LocalLoginNameResolver
from bkuser.common.hashers import make_password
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
    @pytest.mark.parametrize(
        ("login_name", "expected"),
        [
            ("zhangsan@ldap.corp", ("zhangsan", "ldap.corp")),
            ("zhangsan", None),
            ("@ldap.corp", None),
            ("zhangsan@", None),
        ],
    )
    def test_split_legacy_login_name(self, login_name, expected):
        assert LocalLoginNameResolver.split_legacy_login_name(login_name) == expected

    @pytest.fixture
    def legacy_data_source(self, random_tenant, bare_local_data_source) -> DataSource:
        """2.x 迁移的数据源：bk_username 为 `原始用户名@ldap.corp`，用户名后缀为 `_ldap.corp`"""
        DataSourceUsernameGenerateConfig.objects.create(
            data_source=bare_local_data_source, rule=DataSourceUsernameGenerateRule.ADD_AFFIX, suffix="_ldap.corp"
        )
        TenantUserIDGenerateConfig.objects.create(
            data_source=bare_local_data_source,
            target_tenant=random_tenant,
            rule=TenantUserIdRuleEnum.RAW_USERNAME_WITH_DOMAIN,
            domain="ldap.corp",
        )
        _create_identity_info(bare_local_data_source, "zhangsan_ldap.corp")
        return bare_local_data_source

    @pytest.fixture
    def plain_data_source(self, bare_local_data_source_b) -> DataSource:
        _create_identity_info(bare_local_data_source_b, "zhangsan")
        return bare_local_data_source_b

    @pytest.mark.parametrize(
        ("login_name", "expected"),
        [
            # 兼容 2.x 的 `原始用户名@登录域`
            ("zhangsan@ldap.corp", ["zhangsan_ldap.corp"]),
            # 存储用户名
            ("zhangsan_ldap.corp", ["zhangsan_ldap.corp"]),
            ("zhangsan", ["zhangsan"]),
            # 登录域不存在
            ("zhangsan@unknown.corp", []),
        ],
    )
    def test_build_identity_info_query(self, legacy_data_source, plain_data_source, login_name, expected):
        query = LocalLoginNameResolver.build_identity_info_query(
            [legacy_data_source.id, plain_data_source.id], login_name
        )

        assert sorted(LocalDataSourceIdentityInfo.objects.filter(query).values_list("username", flat=True)) == expected

    def test_domain_out_of_data_sources(self, legacy_data_source, plain_data_source):
        """登录域对应的数据源不在认证源的生效范围内"""
        query = LocalLoginNameResolver.build_identity_info_query([plain_data_source.id], "zhangsan@ldap.corp")

        assert not LocalDataSourceIdentityInfo.objects.filter(query).exists()

    def test_username_with_domain_rule(self, random_tenant, plain_data_source):
        """`用户名@登录域` 规则（没有用户名前后缀）同样兼容"""
        TenantUserIDGenerateConfig.objects.create(
            data_source=plain_data_source,
            target_tenant=random_tenant,
            rule=TenantUserIdRuleEnum.USERNAME_WITH_DOMAIN,
            domain="corp",
        )
        query = LocalLoginNameResolver.build_identity_info_query([plain_data_source.id], "zhangsan@corp")

        assert list(LocalDataSourceIdentityInfo.objects.filter(query).values_list("username", flat=True)) == [
            "zhangsan"
        ]


def _create_identity_info(data_source: DataSource, username: str) -> LocalDataSourceIdentityInfo:
    user = DataSourceUser.objects.create(data_source=data_source, code=username, username=username, full_name=username)
    return LocalDataSourceIdentityInfo.objects.create(
        user=user, data_source=data_source, username=username, password=make_password("Passw0rd!2024")
    )
