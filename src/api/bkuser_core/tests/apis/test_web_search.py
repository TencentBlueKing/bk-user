"""全局搜索的权限、真实命中、排序和数量限制回归。"""

from unittest.mock import PropertyMock, patch

import pytest
from django.db.models import Q
from rest_framework.test import APIRequestFactory

from bkuser_core.api.web.search.views import Permission, SearchApi
from bkuser_core.bkiam.exceptions import IAMPermissionDenied
from bkuser_core.departments.models import Department
from bkuser_core.profiles.models import DynamicFieldInfo, Profile

pytestmark = pytest.mark.django_db
TEST_ID_BASE = 987650


@pytest.fixture(autouse=True)
def search_environment(monkeypatch, settings):
    """准备测试部门、权限范围和展示字段，隔离无关的登录记录查询。"""
    settings.DEFAULT_LOGO_DATA = "data:image/png;base64,DEFAULT"
    Department.objects.bulk_create([
        Department(id=TEST_ID_BASE + index, name=f"测试部门 {index}", category_id=TEST_ID_BASE,
                   tree_id=TEST_ID_BASE + index, lft=1, rght=2, level=0)
        for index in (1, 2, 3)
    ])
    allowed_ids = [TEST_ID_BASE + index for index in (1, 2)]
    monkeypatch.setattr(Permission, "make_filter_of_department", lambda *args: Q(departments__id__in=allowed_ids))
    monkeypatch.setattr(Permission, "make_department_filter", lambda *args: Q(id__in=allowed_ids))
    monkeypatch.setattr("bkuser_core.api.web.search.views.get_operator", lambda request: "search-operator")
    monkeypatch.setattr(
        "bkuser_core.api.web.search.serializers.get_category_display_name_map", lambda: {TEST_ID_BASE: "测试目录"}
    )
    monkeypatch.setattr(
        "bkuser_core.api.web.utils.get_extras_default_from_local_cache",
        lambda: DynamicFieldInfo.objects.get_extras_default_values(),
    )
    # 最近登录记录与搜索选择无关，隔离该展示属性，搜索本身使用真实 ORM 和关联表。
    with patch.object(Profile, "last_login_time", new_callable=PropertyMock, return_value=None):
        yield


@pytest.fixture
def make_profiles():
    """批量创建测试用户，并建立指定的部门关联。"""
    sequence = 0

    def create(count=1, department_ids=(1,), **fields):
        """在独立 ID 范围内创建用户，避免触发同步和审计信号。"""
        nonlocal sequence
        profiles = []
        for _ in range(count):
            sequence += 1
            # MySQL bulk_create 不会回填自增主键，显式指定 ID 以便跨数据库建立部门关联。
            # 使用独立 ID 段，避免与数据迁移创建的 admin、默认部门冲突。
            data = {
                "id": TEST_ID_BASE + sequence, "username": f"user-{sequence}",
                "display_name": "普通用户", "category_id": TEST_ID_BASE,
            }
            data.update(fields)
            profiles.append(Profile(**data))
        Profile.objects.bulk_create(profiles)
        Department.profiles.through.objects.bulk_create([
            Department.profiles.through(department_id=TEST_ID_BASE + department_id, profile_id=profile.pk)
            for profile in profiles for department_id in department_ids
        ])
        return profiles

    return create


def add_field(name="active", enabled=True, builtin=False, order=1, **fields):
    """创建指定启用状态和内置属性的自定义字段。"""
    field = DynamicFieldInfo(
        name=name, display_name=f"测试字段 {name}", type="string",
        order=order, enabled=enabled, builtin=builtin, **fields,
    )
    DynamicFieldInfo.objects.bulk_create([field])
    return field


def search(keyword="ceshi", **parameters):
    """通过实际全局搜索视图发送请求，保留视图内的部门权限过滤。"""
    request = APIRequestFactory().get("/api/v1/web/search/", {"keyword": keyword, **parameters})
    return SearchApi.as_view(authentication_classes=[], permission_classes=[], throttle_classes=[])(request)


def groups(response):
    """确认请求成功，并按命中字段整理响应分组。"""
    assert response.status_code == 200, response.data
    return {group["type"]: group["items"] for group in response.data}


def users(response):
    """提取所有用户分组中的结果，排除部门分组。"""
    return [item for name, items in groups(response).items() if name != "department" for item in items]


@pytest.mark.parametrize("field", ["username", "display_name", "email", "telephone", "qq"])
def test_standard_hits_survive_more_than_100_invalid_extra_candidates(make_profiles, field):
    """大量无效自定义字段命中不能挤占标准字段的有效结果。"""
    add_field()
    make_profiles(205, extras={"removed": "ceshi", "active": "other"})
    target = make_profiles(**{field: "ceshi"})[0]
    result = groups(search(max_items=1))
    assert [item["id"] for item in result[field]] == [target.pk]
    assert sum(map(len, result.values())) == 1


def test_display_name_and_username_find_the_same_target(make_profiles):
    """用户名和全名均应找到同一目标用户，避免重现客户现场的漏返。"""
    make_profiles(21, extras={"removed": "ceshi"})
    target = make_profiles(username="ceshi", display_name="测试用户")[0]
    assert users(search())[0]["id"] == target.pk
    assert users(search("测试用户"))[0]["id"] == target.pk


def test_exact_username_precedes_lower_id_partial_and_email_hits(make_profiles):
    """用户名精确命中优先于低 ID 用户的全名、邮箱和用户名模糊命中。"""
    make_profiles(30, display_name="ceshi")
    make_profiles(username="prefix-ceshi", email="ceshi@example.com")
    target = make_profiles(username="ceshi", email="ceshi@example.com")[0]
    result = groups(search(max_items=1))
    assert [item["id"] for item in result["username"]] == [target.pk]
    assert not result["email"]


def test_exact_usernames_in_different_directories_use_id_order(make_profiles):
    """不同目录下的同名账号均可精确命中，并按 ID 顺序应用数量限制。"""
    targets = [make_profiles(username="ceshi", category_id=index)[0] for index in (1, 2, 3)]
    assert [item["id"] for item in users(search(max_items=2))] == [obj.pk for obj in targets[:2]]


def test_non_exact_multifield_hits_keep_email_classification(make_profiles):
    """没有精确用户名命中时，多字段命中仍沿用邮箱优先的归类规则。"""
    target = make_profiles(username="prefix-ceshi", email="ceshi@example.com")[0]
    result = groups(search())
    assert [item["id"] for item in result["email"]] == [target.pk]
    assert not result["username"]


@pytest.mark.parametrize("field", ["username", "display_name", "email"])
def test_standard_case_insensitive_matching_and_nullable_fields(make_profiles, field):
    """标准字段忽略大小写匹配，其他可空字段不应导致分类异常。"""
    fields = {"email": None, "telephone": None, "qq": "", "display_name": None, field: "CaseUser"}
    target = make_profiles(**fields)[0]
    assert groups(search("caseuser"))[field][0]["id"] == target.pk


def test_active_extras_cannot_displace_standard_hits(make_profiles):
    """优先保留标准字段命中，剩余名额再由有效自定义字段结果补足。"""
    add_field()
    extras = make_profiles(21, extras={"active": "prefix-ceshi-suffix"})
    target = make_profiles(username="ceshi")[0]
    result = groups(search(max_items=2))
    assert result["username"][0]["id"] == target.pk
    assert [item["id"] for item in result["extras"]] == [extras[0].pk]


def test_invalid_extra_candidates_do_not_use_quota_across_batches(make_profiles):
    """跨过一批以上的无效候选后，仍能找到后面的有效自定义字段命中。"""
    add_field()
    add_field("disabled", enabled=False, order=2)
    add_field("builtin", builtin=True, order=3)
    make_profiles(205, extras={"removed": "ceshi", "disabled": "ceshi", "builtin": "ceshi", "active": "other"})
    target = make_profiles(extras={"active": "prefix-ceshi-suffix"})[0]
    assert groups(search(max_items=1))["extras"][0]["id"] == target.pk


def test_json_key_match_does_not_hide_later_valid_extra_value(make_profiles):
    """仅 JSON 键名匹配不能占用名额，应继续查找字段值真正匹配的用户。"""
    add_field("ceshi_key")
    make_profiles(25, extras={"ceshi_key": "other"})
    target = make_profiles(extras={"ceshi_key": "ceshi"})[0]
    assert users(search(max_items=1))[0]["id"] == target.pk


@pytest.mark.parametrize("value,matched", [
    ("prefix-CESHI-suffix", True), (["ceshi", "other"], True),
    (["prefix-ceshi-suffix"], False), (123, False), (None, False),
])
def test_valid_extra_string_and_container_search(make_profiles, value, matched):
    """字符串支持忽略大小写的模糊搜索，列表保持成员匹配并跳过无效值。"""
    add_field()
    target = make_profiles(extras={"active": value})[0]
    result = users(search())
    assert [item["id"] for item in result] == ([target.pk] if matched else [])


def test_multiple_extra_hits_and_multiple_departments_return_one_user(make_profiles):
    """同一用户的多字段、多部门命中只返回一次，并展示首个有效命中字段。"""
    add_field()
    add_field("second", order=2)
    target = make_profiles(department_ids=(1, 2), extras={"active": "ceshi", "second": "ceshi"})[0]
    result = users(search())
    assert [item["id"] for item in result] == [target.pk]
    assert result[0]["hit_extra_display_name"] == "测试字段 active"


def test_standard_department_join_is_deduplicated_before_limit(make_profiles):
    """标准字段结果先消除部门关联重复，再应用用户数量限制。"""
    first = make_profiles(department_ids=(1, 2), username="ceshi")[0]
    second = make_profiles(username="prefix-ceshi")[0]
    assert [item["id"] for item in users(search(max_items=2))] == [first.pk, second.pk]


@pytest.mark.parametrize("field", ["username", "extras"])
def test_unauthorized_hits_never_return_or_use_quota(make_profiles, field):
    """无部门权限的标准字段或自定义字段命中不能返回，也不能占用名额。"""
    add_field()
    fields = {"username": "ceshi"} if field == "username" else {"extras": {"active": "ceshi"}}
    make_profiles(department_ids=(3,), **fields)
    target = make_profiles(display_name="ceshi")[0]
    assert [item["id"] for item in users(search(max_items=1))] == [target.pk]


def test_department_permission_and_independent_limit_are_preserved():
    """部门搜索继续应用原有权限范围和独立数量限制。"""
    Department.objects.filter(id__in=[TEST_ID_BASE + index for index in (1, 2, 3)]).update(name="ceshi")
    result = groups(search(max_items=1))
    assert [item["id"] for item in result["department"]] == [TEST_ID_BASE + 1]


@pytest.mark.parametrize("method,search_method", [
    ("make_filter_of_department", "_search_profiles"), ("make_department_filter", "_search_departments"),
])
def test_permission_denial_is_preserved(monkeypatch, method, search_method):
    """用户和部门搜索均应保留权限拒绝行为。"""
    def deny(*args):
        """模拟权限中心拒绝当前操作者访问。"""
        raise IAMPermissionDenied()

    monkeypatch.setattr(Permission, method, deny)
    with pytest.raises(IAMPermissionDenied):
        getattr(SearchApi(), search_method)("search-operator", "ceshi", 20)


@pytest.mark.parametrize("parameters,expected", [
    ({}, 20), ({"max_items": 40}, 40), ({"page_size": 40}, 40),
    ({"max_items": 2, "page_size": 40}, 2), ({"max_items": 500}, 100),
    ({"page_size": 500}, 100), ({"max_items": 0}, 0),
    ({"max_items": 0, "page_size": 40}, 0),
])
def test_limits_defaults_legacy_alias_and_precedence(make_profiles, parameters, expected):
    """验证默认数量、旧参数兼容、统一参数优先级及零值和最大值边界。"""
    make_profiles(110, display_name="ceshi")
    assert len(users(search(**parameters))) == expected


@pytest.mark.parametrize("parameter,value", [
    ("max_items", -1), ("page_size", -1), ("max_items", "invalid"), ("page_size", "invalid"),
])
def test_invalid_limits_return_validation_error(parameter, value):
    """非法数量参数沿用项目统一的业务校验错误响应。"""
    response = search(**{parameter: value})
    assert response.status_code == 200
    assert response.data["result"] is False
    assert parameter in response.data["message"]


def test_disabled_users_remain_searchable_and_response_shape_is_preserved(make_profiles):
    """保留已禁用用户的搜索能力和响应结构，不泄漏内部排序字段。"""
    target = make_profiles(username="ceshi", enabled=False)[0]
    response = search()
    assert list(groups(response)) == ["username", "display_name", "email", "telephone", "qq", "extras"]
    result = users(response)
    assert result[0]["id"] == target.pk
    assert result[0]["enabled"] is False
    assert "search_priority" not in result[0]


def test_empty_search_keeps_six_empty_user_groups():
    """没有命中时，继续返回前端依赖的六个空用户分组。"""
    result = groups(search())
    assert list(result) == ["username", "display_name", "email", "telephone", "qq", "extras"]
    assert not any(result.values())
