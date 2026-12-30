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
from bkuser.apps.data_source.constants import FieldMappingOperation
from bkuser.apps.data_source.data_models import DataSourceUserFieldMapping
from bkuser.apps.sync.converters import DataSourceUserConverter
from bkuser.apps.sync.loggers import TaskLogger
from bkuser.apps.tenant.constants import UserFieldDataType
from bkuser.apps.tenant.models import TenantUserCustomField
from bkuser.plugins.models import RawDataSourceUser

pytestmark = pytest.mark.django_db


class TestDataSourceUserConverter:
    """测试将 RawDataSourceUser 转换成 DataSourceUser 对象"""

    @pytest.fixture
    def logger(self) -> TaskLogger:
        return TaskLogger()

    def test_get_field_mapping_from_data_source(self, bare_general_data_source, logger):
        bare_general_data_source.field_mapping = [
            {
                "source_field": "username",
                "mapping_operation": FieldMappingOperation.DIRECT,
                "target_field": "username",
            },
            {
                "source_field": "full_name",
                "mapping_operation": FieldMappingOperation.DIRECT,
                "target_field": "full_name",
            },
        ]
        bare_general_data_source.save()

        assert DataSourceUserConverter(bare_general_data_source, logger).field_mapping == [
            DataSourceUserFieldMapping(
                source_field="username",
                mapping_operation=FieldMappingOperation.DIRECT,
                target_field="username",
            ),
            DataSourceUserFieldMapping(
                source_field="full_name",
                mapping_operation=FieldMappingOperation.DIRECT,
                target_field="full_name",
            ),
        ]

    def test_get_field_mapping_from_tenant_user_fields(
        self, bare_local_data_source, tenant_user_custom_fields, logger
    ):
        assert DataSourceUserConverter(bare_local_data_source, logger).field_mapping == [
            DataSourceUserFieldMapping(source_field=f, mapping_operation=FieldMappingOperation.DIRECT, target_field=f)
            for f in [
                "username",
                "full_name",
                "email",
                "phone",
                "phone_country_code",
                "age",
                "gender",
                "region",
                "sport_hobby",
            ]
        ]

    def test_convert_user_enum_field_default(self, bare_local_data_source, tenant_user_custom_fields, logger):
        raw_zhangsan = RawDataSourceUser(
            code="zhangsan",
            properties={
                "username": "zhangsan",
                "full_name": "张三",
                "email": "zhangsan@m.com",
                "phone": "13512345671",
                # 给个浮点数用于测试
                "age": "18.5",
                "region": "beijing",
                # 字符串表示列表也是支持的
                "sport_hobby": "跑步, 高尔夫",
            },
            leaders=[],
            departments=["company"],
        )

        zhangsan = DataSourceUserConverter(bare_local_data_source, logger).convert(raw_zhangsan)
        assert zhangsan.code == "zhangsan"
        assert zhangsan.username == "zhangsan"
        assert zhangsan.full_name == "张三"
        assert zhangsan.email == "zhangsan@m.com"
        assert zhangsan.phone == "13512345671"
        assert zhangsan.phone_country_code == "86"
        assert zhangsan.extras == {
            "age": 18.5,
            "gender": "male",
            "region": "beijing",
            "sport_hobby": ["running", "golf"],
        }

    def test_convert_use_string_field_default(self, bare_local_data_source, tenant_user_custom_fields, logger):
        raw_lisi = RawDataSourceUser(
            code="lisi",
            properties={
                "username": "lisi",
                "full_name": "李四",
                "email": "lisi@m.com",
                "phone": "13512345672",
                "phone_country_code": "63",
                "age": "28",
                "gender": "女",
                "sport_hobby": "游泳, 高尔夫",
            },
            leaders=["zhangsan"],
            departments=["dept_a", "center_aa"],
        )

        lisi = DataSourceUserConverter(bare_local_data_source, logger).convert(raw_lisi)
        assert lisi.code == "lisi"
        assert lisi.username == "lisi"
        assert lisi.full_name == "李四"
        assert lisi.email == "lisi@m.com"
        assert lisi.phone == "13512345672"
        assert lisi.phone_country_code == "63"
        assert lisi.extras == {"age": 28, "gender": "female", "region": "china", "sport_hobby": ["swimming", "golf"]}

    def test_convert_with_not_same_field_name_mapping(self, bare_local_data_source, tenant_user_custom_fields, logger):
        raw_lisi = RawDataSourceUser(
            code="lisi",
            properties={
                "username": "lisi",
                "full_name": "李四",
                "email": "lisi@m.com",
                "phone": "13512345672",
                "phone_country_code": "63",
                "age": "28",
                "gender": "女",
                "sport_hobby": "高尔夫",
                "custom_region": "shanghai",
            },
            leaders=["zhangsan"],
            departments=["dept_a", "center_aa"],
        )

        converter = DataSourceUserConverter(bare_local_data_source, logger)
        # 修改数据以生成不同字段名映射的比较麻烦，这里采用的是直接修改 Converter 的 field_mapping 属性
        converter.field_mapping[-2].source_field = "custom_region"

        lisi = converter.convert(raw_lisi)
        assert lisi.extras == {"age": 28, "gender": "female", "sport_hobby": ["golf"], "region": "shanghai"}

    def test_convert_with_invalid_username(self, bare_local_data_source, logger):
        raw_user = RawDataSourceUser(code="test", properties={}, leaders=[], departments=[])
        with pytest.raises(ValueError, match="username is required"):
            DataSourceUserConverter(bare_local_data_source, logger).convert(raw_user)

        raw_user.properties["username"] = "李四"
        with pytest.raises(ValueError, match="not match pattern"):
            DataSourceUserConverter(bare_local_data_source, logger).convert(raw_user)

    def test_convert_without_full_nane(self, bare_local_data_source, logger):
        raw_user = RawDataSourceUser(
            code="test", properties={"username": "test", "full_name": ""}, leaders=[], departments=[]
        )
        with pytest.raises(ValueError, match="full_name is required"):
            DataSourceUserConverter(bare_local_data_source, logger).convert(raw_user)

    def test_convert_with_invalid_email(self, bare_local_data_source, logger):
        raw_user = RawDataSourceUser(
            code="test",
            properties={"username": "test", "full_name": "test", "email": "test"},
            leaders=[],
            departments=[],
        )
        with pytest.raises(ValueError, match="provided but not match pattern"):
            DataSourceUserConverter(bare_local_data_source, logger).convert(raw_user)

    def test_convert_with_invalid_phone_number(self, bare_local_data_source, logger):
        raw_user = RawDataSourceUser(
            code="test",
            properties={"username": "test", "full_name": "test", "phone": "1", "phone_country_code": "44"},
            leaders=[],
            departments=[],
        )
        with pytest.raises(ValueError, match="phone number"):
            DataSourceUserConverter(bare_local_data_source, logger).convert(raw_user)

    def test_covert_with_invalid_number(self, bare_local_data_source, tenant_user_custom_fields, logger):
        raw_zhangsan = RawDataSourceUser(
            code="zhangsan",
            properties={
                "username": "zhangsan",
                "full_name": "张三",
                "email": "zhangsan@m.com",
                "phone": "13512345671",
                "age": "18.5x",
                "region": "beijing",
                "gender": "男",
                "sport_hobby": "跑步,高尔夫",
            },
            leaders=[],
            departments=["company"],
        )
        with pytest.raises(ValueError, match="不是合法数字"):
            DataSourceUserConverter(bare_local_data_source, logger).convert(raw_zhangsan)

    def test_covert_with_invalid_enum(self, bare_local_data_source, tenant_user_custom_fields, logger):
        raw_zhangsan = RawDataSourceUser(
            code="zhangsan",
            properties={
                "username": "zhangsan",
                "full_name": "张三",
                "email": "zhangsan@m.com",
                "phone": "13512345671",
                "age": "18.5",
                "region": "beijing",
                "gender": "military_helicopter",
                "sport_hobby": "跑步,高尔夫",
            },
            leaders=[],
            departments=["company"],
        )

        with pytest.raises(ValueError, match="不在可选项"):
            DataSourceUserConverter(bare_local_data_source, logger).convert(raw_zhangsan)

    def test_covert_with_invalid_multi_enum(self, bare_local_data_source, tenant_user_custom_fields, logger):
        raw_zhangsan = RawDataSourceUser(
            code="zhangsan",
            properties={
                "username": "zhangsan",
                "full_name": "张三",
                "email": "zhangsan@m.com",
                "phone": "13512345671",
                "age": "18",
                "region": "beijing",
                "sport_hobby": "paragliding, 高尔夫",
            },
            leaders=[],
            departments=["company"],
        )

        with pytest.raises(ValueError, match="不在可选项"):
            DataSourceUserConverter(bare_local_data_source, logger).convert(raw_zhangsan)

    def test_normalize_raw_fields(self, bare_local_data_source, tenant_user_custom_fields, logger):
        converter = DataSourceUserConverter(bare_local_data_source, logger)
        raw = RawDataSourceUser(
            code="test",
            properties={"username": "test", "full_name": "用户", "region": " 北京 ", "gender": " 女 "},
            leaders=[],
            departments=[],
        )
        assert converter.convert(raw).extras == {
            "age": 0,
            "region": "北京",
            "gender": "female",
            "sport_hobby": ["running", "swimming"],
        }
        raw.properties["age"] = "NaN"
        with pytest.raises(ValueError, match="不是合法数字"):
            converter.convert(raw)

    def test_convert_number_field_empty_and_zero(self, bare_local_data_source, logger):
        TenantUserCustomField.objects.create(
            tenant_id=bare_local_data_source.owner_tenant_id,
            name="opt_num",
            display_name="可选数字",
            data_type=UserFieldDataType.NUMBER,
            required=False,
            unique=True,
            default="",
        )
        TenantUserCustomField.objects.create(
            tenant_id=bare_local_data_source.owner_tenant_id,
            name="req_num",
            display_name="必填数字",
            data_type=UserFieldDataType.NUMBER,
            required=True,
            unique=True,
            default="",
        )

        raw_missing_req = RawDataSourceUser(
            code="u1", properties={"username": "u1", "full_name": "用户1"}, leaders=[], departments=[]
        )
        with pytest.raises(ValueError, match="字段 必填数字 必须填值"):
            DataSourceUserConverter(bare_local_data_source, logger).convert(raw_missing_req)

        raw_with_zero = RawDataSourceUser(
            code="u2",
            properties={"username": "u2", "full_name": "用户2", "opt_num": "", "req_num": "0"},
            leaders=[],
            departments=[],
        )
        u2 = DataSourceUserConverter(bare_local_data_source, logger).convert(raw_with_zero)
        assert u2.extras == {"opt_num": "", "req_num": 0}
