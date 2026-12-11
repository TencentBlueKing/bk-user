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
import gevent.monkey
import grpc.experimental.gevent
from django.conf import settings
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.sdk.trace.sampling import _KNOWN_SAMPLERS

from .instrumentor import BKUserInstrumentor


def setup_trace_config() -> None:
    # 注：测试用的 jaeger 也是直接使用 otlp_exporter 即可
    # pypi ref: https://pypi.org/project/opentelemetry-exporter-jaeger/
    # Since v1.35, the Jaeger supports OTLP natively. Please use the OTLP exporter instead.
    if not isinstance(trace.get_tracer_provider(), trace.ProxyTracerProvider):
        return

    # Gunicorn gevent Worker 下需在创建 gRPC Exporter 前接入 gevent 事件循环，避免 C++ grpcio 阻塞并发协程；
    # 通过 is_module_patched 判断，确保 Celery 等非 gevent 进程仍使用原生 gRPC IO 引擎
    if gevent.monkey.is_module_patched("socket"):
        grpc.experimental.gevent.init_gevent()

    provider = TracerProvider(
        resource=Resource.create(
            {
                "service.name": settings.OTEL_SERVICE_NAME,
                "bk.data.token": settings.OTEL_DATA_TOKEN,
            },
        ),
        sampler=_KNOWN_SAMPLERS[settings.OTEL_SAMPLER],  # type: ignore
    )
    otlp_exporter = OTLPSpanExporter(endpoint=settings.OTEL_GRPC_URL, insecure=True)
    provider.add_span_processor(BatchSpanProcessor(otlp_exporter))
    trace.set_tracer_provider(provider)


def setup_by_settings() -> None:
    if not settings.ENABLE_OTEL_TRACE:
        return

    setup_trace_config()
    BKUserInstrumentor().instrument()
