# -*- coding: utf-8 -*-
"""批量精确账号查询与原 IF/CONCAT 查询的数据库及接口回归。"""

from itertools import chain

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils.timezone import now
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory

from bkuser_core.profiles.models import Profile
from bkuser_core.profiles.v2.filters import ProfileSearchFilter
from bkuser_core.profiles.v2.views import ProfileViewSet

pytestmark = pytest.mark.django_db
TEST_CATEGORY = 987650


@pytest.fixture(params=["default.local", "main.local"])
def accounts(request, monkeypatch, settings):
    default_domain = request.param
    settings.ENABLE_PROFILE_SENSITIVE_FILTER = False
    settings.ENABLE_DEFERRED_PAGINATION = False
    settings.DEFERRED_PAGINATION_MIN_OFFSET = 1
    settings.USER_LIST_NO_PAGE_LIMIT = 100
    settings.MAX_PAGE_SIZE = 10000
    for module in ("bkuser_core.profiles.v2.filters", "bkuser_core.profiles.v2.views"):
        monkeypatch.setattr(f"{module}.get_default_category_domain_from_local_cache", lambda: default_domain)
    monkeypatch.setattr("bkuser_core.profiles.v2.serializers.get_extras_default_from_local_cache", lambda: {})
    Profile.objects.bulk_create(
        [
            Profile(username=username, domain=domain, category_id=TEST_CATEGORY + number, enabled=enabled)
            for number, (username, domain, enabled) in enumerate(
                [
                    ("admin", default_domain, True),
                    ("alice", default_domain, True),
                    ("admin", "test.com", True),
                    ("bob", "test.com", True),
                    ("admin", "corp.local", True),
                    ("disabled", default_domain, False),
                    ("a", "test.com", True),
                    ("admin", None, True),
                ]
            )
        ]
    )
    return default_domain


def base_queryset():
    return Profile.objects.filter(category_id__gte=TEST_CATEGORY, category_id__lt=TEST_CATEGORY + 8)


def legacy_make_lookups(self, query_data, queryset, search_field):
    """固定原查询作为对照，实际交由数据库执行，不在 Python 中模拟比较规则。"""
    if search_field != "username":
        return super(ProfileSearchFilter, self).make_lookups(query_data, queryset, search_field)
    from bkuser_core.profiles.v2.filters import get_default_category_domain_from_local_cache

    default_domain = get_default_category_domain_from_local_cache()
    condition = 'if(`domain`=%s, `username`, CONCAT(`username`, "@", `domain`))'
    queryset = queryset.filter(self.make_time_filter(query_data))
    exact, fuzzy = query_data.get("exact_lookups"), query_data.get("fuzzy_lookups")
    if exact:
        lookup_sql = " OR ".join([f"({condition}=%s )"] * len(exact))
        lookups = exact
    elif fuzzy:
        lookup_sql = " OR ".join([f"{condition} LIKE %s"] * len(fuzzy))
        lookups = [f"%{value}%" for value in fuzzy]
    else:
        return queryset
    if fuzzy:
        queryset = self._try_best_match(query_data.get("best_match"), queryset, condition, [default_domain])
    params = list(chain.from_iterable(zip([default_domain] * len(lookups), lookups)))
    return queryset.extra(where=[lookup_sql], params=params)


@pytest.mark.parametrize(
    "values,expected",
    [
        (["admin", "alice"], [("admin", "default"), ("alice", "default")]),
        (["admin@test.com", "bob@test.com"], [("admin", "test.com"), ("bob", "test.com")]),
        (
            ["admin", "admin@test.com", "admin@corp.local"],
            [("admin", "default"), ("admin", "test.com"), ("admin", "corp.local")],
        ),
        (["admin", "admin", "missing"], [("admin", "default")]),
        (["missing"], []),
        (["admin@{default}"], []),
        (["admin@{upper_default}"], []),
        (["admin", "admin@{default}", "bob@test.com"], [("admin", "default"), ("bob", "test.com")]),
        (["disabled"], []),
        (["admin@TEST.COM"], [("admin", "test.com")]),
        (["ADMIN", "ALICE", "BOB@TEST.COM"], [("admin", "default"), ("alice", "default"), ("bob", "test.com")]),
    ],
)
def test_exact_matches_legacy_and_expected_accounts(accounts, values, expected):
    """验证精确查询与旧逻辑一致，并匹配预期的默认域及跨域账号。"""
    values = [value.format(default=accounts, upper_default=accounts.upper()) for value in values]
    data = {"exact_lookups": values}
    queryset = base_queryset().filter(enabled=True)
    search = ProfileSearchFilter()
    actual = search.make_lookups(data, queryset, "username")
    legacy = legacy_make_lookups(search, data, queryset, "username")
    assert list(actual.values_list("pk", flat=True)) == list(legacy.values_list("pk", flat=True))
    assert list(actual.values_list("username", "domain")) == [
        (username, accounts if domain == "default" else domain) for username, domain in expected
    ]


@pytest.mark.parametrize(
    "values",
    [
        [""],
        ["admin @test.com"],
        ["admin@"],
        ["@test.com"],
        ["admin@test.com@other"],
        ["admin "],
        ["admin@test.com "],
        ["admin%", "admin_"],
        ["a" * 33],
        ["admin@" + "a" * 17],
        ["admin", "' OR 1=1 --"],
    ],
)
def test_noncanonical_inputs_keep_legacy_string_comparison(accounts, values):
    """验证异常格式参数整批回退原 SQL，保留原有字符串比较结果。"""
    search = ProfileSearchFilter()
    data = {"exact_lookups": values}
    actual = search.make_lookups(data, base_queryset(), "username")
    legacy = legacy_make_lookups(search, data, base_queryset(), "username")
    assert actual.query.sql_with_params() == legacy.query.sql_with_params()
    assert list(actual.values_list("pk", flat=True)) == list(legacy.values_list("pk", flat=True))


def test_exact_sql_groups_usernames_and_uses_parameters(accounts):
    """验证精确查询按域分组使用 IN，并通过参数绑定传入账号。"""
    values = ["admin", "alice", "admin@test.com", "bob@test.com"]
    queryset = ProfileSearchFilter().make_lookups({"exact_lookups": values}, base_queryset(), "username")
    sql, params = queryset.query.sql_with_params()
    where_sql = sql.split(" WHERE ", 1)[1].upper()
    assert "CONCAT(" not in where_sql and "IF(" not in where_sql
    assert where_sql.count(" IN (") == 2
    assert "alice" not in sql and "test.com" not in sql
    assert "alice" in params and "test.com" in params
    with CaptureQueriesContext(connection) as captured:
        assert queryset.count() == 4
    assert "CONCAT(" not in captured[0]["sql"].upper()


@pytest.mark.parametrize(
    "data,field",
    [
        ({"fuzzy_lookups": ["test.com"]}, "username"),
        ({"fuzzy_lookups": ["min@test", "alice"], "best_match": True}, "username"),
        ({"fuzzy_lookups": ["ad", "%", "_"]}, "username"),
        ({"exact_lookups": ["admin", "alice"], "fuzzy_lookups": ["ignored"], "best_match": True}, "username"),
        ({"exact_lookups": ["test.com"]}, "domain"),
        ({}, "username"),
    ],
)
def test_other_modes_and_best_match_keep_legacy_results(accounts, data, field):
    """验证模糊查询、其他字段查询及最短匹配排序保持原有行为。"""
    search = ProfileSearchFilter()
    actual = search.make_lookups(data, base_queryset(), field)
    legacy = legacy_make_lookups(search, data, base_queryset(), field)
    assert list(actual.values_list("pk", flat=True)) == list(legacy.values_list("pk", flat=True))
    assert actual.query.extra_select == legacy.query.extra_select
    assert actual.query.extra_order_by == legacy.query.extra_order_by
    if not data.get("exact_lookups") or field != "username":
        assert actual.query.sql_with_params() == legacy.query.sql_with_params()


@pytest.mark.parametrize("boundary,expected_count", [("since", 0), ("until", 2)])
def test_time_filters_are_retained(accounts, boundary, expected_count):
    """验证精确查询保留起止时间筛选条件。"""
    data = {"exact_lookups": ["admin", "alice"], "time_field": "create_time", boundary: now()}
    actual = ProfileSearchFilter().make_lookups(data, base_queryset(), "username")
    legacy = legacy_make_lookups(ProfileSearchFilter(), data, base_queryset(), "username")
    assert actual.count() == legacy.count() == expected_count


@pytest.mark.parametrize("include_disabled", [False, True])
@pytest.mark.parametrize("deferred", [False, True])
@pytest.mark.parametrize("ordering", ["id", "-id"])
def test_endpoint_preserves_response_fields_count_order_and_pages(
    accounts, settings, monkeypatch, include_disabled, deferred, ordering
):
    """验证接口响应字段、总数、排序及分页与旧逻辑一致，且不混入其他目录账号。"""
    # 模拟初始化数据或其他目录中的同名账号，验证其不会混入本用例结果。
    Profile.objects.bulk_create(
        [Profile(username="admin", domain=accounts, category_id=TEST_CATEGORY - 1)]
    )
    settings.ENABLE_DEFERRED_PAGINATION = deferred
    params = {
        "lookup_field": "username",
        "exact_lookups": "admin,alice,admin@test.com,bob@test.com,admin@corp.local,disabled",
        "fields": "id,username,domain,enabled",
        "include_disabled": str(include_disabled).lower(),
        "ordering": ordering,
        "page_size": 2,
    }
    view = ProfileViewSet.as_view(
        {"get": "list"},
        queryset=base_queryset(),
        authentication_classes=[],
        permission_classes=[],
        throttle_classes=[],
    )

    def read_pages():
        return [view(APIRequestFactory().get("/api/v2/profiles/", dict(params, page=page))) for page in (1, 2, 3)]

    actual = read_pages()
    with monkeypatch.context() as context:
        context.setattr(ProfileSearchFilter, "make_lookups", legacy_make_lookups)
        legacy = read_pages()
    assert [response.status_code for response in actual] == [200, 200, 200]
    assert [response.data for response in actual] == [response.data for response in legacy]
    expected_count = 6 if include_disabled else 5
    assert all(response.data["count"] == expected_count for response in actual)
    rows = [row for response in actual for row in response.data["results"]]
    assert len({row["id"] for row in rows}) == expected_count
    assert all(set(row) == {"id", "username", "domain", "enabled"} for row in rows)
    assert {row["username"] for row in rows} == (
        {"admin", "alice", "admin@test.com", "bob@test.com", "admin@corp.local"}
        | ({"disabled"} if include_disabled else set())
    )


def test_filter_backend_keeps_include_disabled_semantics(accounts):
    """验证筛选器按 include_disabled 参数保留原有软删除过滤行为。"""
    view = ProfileViewSet()
    params = {"exact_lookups": "disabled", "include_disabled": "false"}
    request = Request(APIRequestFactory().get("/api/v2/profiles/", params))
    assert not ProfileSearchFilter().filter_queryset(request, base_queryset(), view).exists()
    params["include_disabled"] = "true"
    request = Request(APIRequestFactory().get("/api/v2/profiles/", params))
    assert ProfileSearchFilter().filter_queryset(request, base_queryset(), view).count() == 1
