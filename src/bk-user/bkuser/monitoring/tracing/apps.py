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

from celery.signals import beat_init, worker_process_init
from django.apps import AppConfig

from .otel import setup_by_settings
from .sentry import init_sentry_sdk


class TracingConfig(AppConfig):
    name = "bkuser.monitoring.tracing"

    def ready(self):
        # OTel 按进程入口初始化（Web 在 wsgi.py，Celery 在下方信号回调），
        # 避免在 prefork Master 进程提前创建导出线程和 gRPC channel
        init_sentry_sdk(
            django_integrated=True,
            redis_integrated=True,
            celery_integrated=True,
        )


@worker_process_init.connect(weak=False)
def worker_process_init_otel_trace_setup(*args, **kwargs):
    setup_by_settings()


@beat_init.connect(weak=False)
def beat_init_otel_trace_setup(*args, **kwargs):
    setup_by_settings()


@worker_process_init.connect(weak=False)
def worker_process_init_sentry_setup(*args, **kwargs):
    init_sentry_sdk(
        django_integrated=True,
        redis_integrated=True,
        celery_integrated=True,
    )
