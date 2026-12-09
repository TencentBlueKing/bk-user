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
from django.apps import AppConfig

from .sentry import init_sentry_sdk


class TracingConfig(AppConfig):
    name = "bklogin.monitoring.tracing"

    def ready(self):
        # OTel 按进程入口初始化（Web 在 wsgi.py 中初始化），避免在非 Web 进程中提前建线程和连接
        init_sentry_sdk(
            django_integrated=True,
            redis_integrated=False,
            celery_integrated=False,
        )
