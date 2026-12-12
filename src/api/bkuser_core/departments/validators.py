# -*- coding: utf-8 -*-
"""
TencentBlueKing is pleased to support the open source community by making 蓝鲸智云-用户管理(Bk-User) available.
Copyright (C) 2017-2021 THL A29 Limited, a Tencent company. All rights reserved.
Licensed under the MIT License (the "License"); you may not use this file except in compliance with the License.
You may obtain a copy of the License at http://opensource.org/licenses/MIT
Unless required by applicable law or agreed to in writing, software distributed under the License is distributed on
an "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the License for the
specific language governing permissions and limitations under the License.
"""
import logging

from bkuser_core.common.error_codes import error_codes
from bkuser_core.departments.models import Department

logger = logging.getLogger(__name__)


def validate_parent_department_enabled(request, parent: Department, name: str, category_id: int, operator: str) -> None:
    """创建或恢复子组织前，要求直接父组织处于启用状态。"""
    if parent.enabled:
        return

    context = {
        "name": name,
        "parent_id": parent.pk,
        "category_id": category_id,
        "operator": operator,
        "path": request.path,
        "request_id": request.headers.get("X-Request-Id"),
    }
    logger.warning("创建或恢复子组织失败：父组织已禁用或删除，创建信息=%s", context)
    raise error_codes.PARENT_DEPARTMENT_DISABLED.f(
        parent_name=parent.name,
        parent_id=parent.pk,
        parent_code=parent.code or None,
    )
