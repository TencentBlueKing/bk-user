"""组织创建入口的父状态校验、历史恢复兼容性和异常日志回归。"""

from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from django.db import ProgrammingError
from rest_framework.test import APIRequestFactory

from bkuser_core.api.web.department.views import DepartmentListCreateApi
from bkuser_core.bkiam.exceptions import IAMPermissionDenied
from bkuser_core.categories.models import ProfileCategory
from bkuser_core.common.exception_handler import UNKNOWN_ERROR_HINT
from bkuser_core.departments.models import Department
from bkuser_core.departments.signals import post_department_create
from bkuser_core.departments.v2.views import DepartmentViewSet
from bkuser_core.profiles.models import Profile

pytestmark = pytest.mark.django_db
TEST_ID_BASE = 986530
OPERATOR = "department-test-operator"
REQUEST_ID = "department-creation-test-request"


@pytest.fixture(autouse=True)
def creation_environment(monkeypatch, settings):
    settings.ENABLE_IAM = False
    settings.CAN_MANUAL_WRITE_LISTS = ["local"]
    settings.REST_FRAMEWORK = {
        **settings.REST_FRAMEWORK,
        "EXCEPTION_HANDLER": "bkuser_core.common.exception_handler.custom_exception_handler",
    }
    # 创建逻辑使用真实 ORM；隔离与本次校验无关的 Redis、审计存储及外部 Sentry。
    monkeypatch.setattr("bkuser_core.common.cache.clear_cache", Mock())
    monkeypatch.setattr("bkuser_core.common.exception_handler.capture_exception", Mock())
    monkeypatch.setattr(post_department_create, "send", Mock(return_value=[]))


@pytest.fixture
def category():
    return ProfileCategory.objects.create(
        id=TEST_ID_BASE,
        type="local",
        display_name="组织创建测试目录",
        domain="department-creation.test",
    )


@pytest.fixture
def parent(category):
    return Department.objects.create(
        name="测试父组织", code="parent-original-code", category_id=category.pk
    )


@pytest.fixture(params=["web", "v2"])
def department_api(request, settings):
    options = {"authentication_classes": [], "permission_classes": [], "throttle_classes": []}
    if request.param == "web":
        path = "/api/v1/web/departments/"
        view = DepartmentListCreateApi.as_view(**options)
    else:
        path = "/api/v2/departments/"
        view = DepartmentViewSet.as_view({"post": "create"}, **options)

    def post(data, *, raw=True):
        api_request = APIRequestFactory().post(path, data, format="json", HTTP_X_REQUEST_ID=REQUEST_ID)
        api_request.META[settings.OPERATOR_HEADER] = OPERATOR
        if raw:
            api_request.META[settings.FORCE_RAW_RESPONSE_HEADER] = "1"
        api_request.operator = OPERATOR
        return view(api_request)

    return SimpleNamespace(kind=request.param, path=path, post=post)


def create_payload(parent_department, **overrides):
    return {
        "name": "测试子组织",
        "parent": parent_department.pk,
        "category_id": parent_department.category_id,
        **overrides,
    }


def creation_context(department_api, data):
    return {
        "name": data["name"],
        "parent_id": data.get("parent"),
        "category_id": data["category_id"],
        "operator": OPERATOR,
        "path": department_api.path,
        "request_id": REQUEST_ID,
    }


def department_snapshot(category):
    return list(Department.objects.filter(category_id=category.pk).order_by("id").values())


def attach_member(department):
    # 独立 ID 段兼容 MySQL bulk_create 不回填主键的行为。
    member = Profile(
        id=TEST_ID_BASE,
        username="department-creation-member",
        category_id=department.category_id,
    )
    Profile.objects.bulk_create([member])
    department.profiles.add(member)
    return member


def assert_created_signal(instance):
    post_department_create.send.assert_called_once()
    kwargs = post_department_create.send.call_args.kwargs
    assert kwargs["instance"].pk == instance.pk
    assert kwargs["operator"] == OPERATOR


def test_enabled_parent_allows_creation(department_api, parent):
    response = department_api.post(create_payload(parent))

    assert response.status_code == 201, response.data
    child = Department.objects.get(pk=response.data["id"])
    assert child.parent_id == parent.pk
    assert child.category_id == parent.category_id
    assert child.enabled is True
    assert_created_signal(child)


@pytest.mark.parametrize("requested_enabled", [True, False])
def test_disabled_parent_rejects_creation_without_writes(
    department_api, parent, category, requested_enabled
):
    parent.enabled = False
    parent.save(update_fields=["enabled"])
    before = department_snapshot(category)

    response = department_api.post(create_payload(parent, enabled=requested_enabled))

    assert response.status_code == 400
    assert response.data["code"] == "PARENT_DEPARTMENT_DISABLED"
    assert f"父组织“{parent.name}”（ID：{parent.pk}，编码：{parent.code}）" in str(response.data["detail"])
    assert department_snapshot(category) == before
    post_department_create.send.assert_not_called()


def test_disabled_parent_cannot_restore_same_name_record(department_api, parent, category):
    old_child = Department.objects.create(
        name="测试子组织",
        parent=parent,
        category_id=category.pk,
        code="old-child-code",
        enabled=False,
        extras={"history": "retained"},
    )
    member = attach_member(old_child)
    parent.enabled = False
    parent.save(update_fields=["enabled"])
    before = department_snapshot(category)
    memberships = list(old_child.profiles.values_list("pk", flat=True))

    response = department_api.post(
        create_payload(parent, code="incoming-different-code", enabled=False)
    )

    assert response.status_code == 400
    assert response.data["code"] == "PARENT_DEPARTMENT_DISABLED"
    assert department_snapshot(category) == before
    old_child.refresh_from_db()
    assert old_child.enabled is False
    assert old_child.code == "old-child-code"
    assert memberships == [member.pk]
    assert list(old_child.profiles.values_list("pk", flat=True)) == memberships
    post_department_create.send.assert_not_called()


def test_enabled_parent_keeps_existing_same_name_restoration(department_api, parent, category):
    old_child = Department.objects.create(
        name="测试子组织",
        parent=parent,
        category_id=category.pk,
        code="old-child-code",
        enabled=False,
        order=7,
        extras={"history": "retained"},
    )
    member = attach_member(old_child)
    before_count = Department.objects.count()

    response = department_api.post(
        create_payload(parent, code="incoming-different-code", enabled=False, extras={"new": "ignored"})
    )

    assert response.status_code == 201, response.data
    assert response.data["id"] == old_child.pk
    assert Department.objects.count() == before_count
    old_child.refresh_from_db()
    assert old_child.enabled is True
    assert old_child.code == "old-child-code"
    assert old_child.order == 7
    assert old_child.extras == {"history": "retained"}
    assert list(old_child.profiles.values_list("pk", flat=True)) == [member.pk]
    if department_api.kind == "v2":
        assert response.data["code"] == "old-child-code"
    assert_created_signal(old_child)


def test_enabled_same_name_record_still_conflicts(department_api, parent, category):
    Department.objects.create(name="测试子组织", parent=parent, category_id=category.pk)
    before = department_snapshot(category)

    response = department_api.post(create_payload(parent))

    assert response.status_code == 400
    assert response.data["code"] == "DEPARTMENT_NAME_CONFLICT"
    assert department_snapshot(category) == before
    post_department_create.send.assert_not_called()


def test_root_creation_has_no_parent_requirement(department_api, category):
    response = department_api.post({"name": "新根组织", "category_id": category.pk})

    assert response.status_code == 201, response.data
    root = Department.objects.get(pk=response.data["id"])
    assert root.parent_id is None
    assert root.category_id == category.pk
    assert root.enabled is True
    assert_created_signal(root)


def test_missing_parent_keeps_original_error(department_api, parent, category):
    before = department_snapshot(category)
    response = department_api.post(create_payload(parent, parent=TEST_ID_BASE + 100))

    assert response.status_code == 400
    expected = "CANNOT_FIND_DEPARTMENT" if department_api.kind == "web" else "VALIDATION_ERROR"
    assert response.data["code"] == expected
    if department_api.kind == "v2":
        assert "parent" in response.data["fields_detail"]
    assert department_snapshot(category) == before
    post_department_create.send.assert_not_called()


@pytest.mark.parametrize(("parent_code", "display_code"), [("00806147", "00806147"), (None, "None"), ("", "None")])
def test_disabled_parent_logs_context_once_and_preserves_ee_error(department_api, parent, parent_code, display_code):
    parent.enabled = False
    parent.code = parent_code
    parent.save(update_fields=["enabled", "code"])
    data = create_payload(parent, unrelated_secret="must-not-be-logged")

    with (
        patch("bkuser_core.departments.validators.logger.warning") as warning,
        patch("bkuser_core.common.exception_handler.logger.exception") as exception,
    ):
        response = department_api.post(data, raw=False)

    assert response.status_code == 200
    assert response.data["result"] is False
    assert response.data["code"] == -1
    assert response.data["data"] is None
    assert f"父组织“{parent.name}”（ID：{parent.pk}，编码：{display_code}）" in str(response.data["message"])
    warning.assert_called_once()
    assert warning.call_args.args[-1] == creation_context(department_api, data)
    assert "must-not-be-logged" not in str(warning.call_args)
    exception.assert_not_called()
    post_department_create.send.assert_not_called()


def test_disabled_parent_logs_resolved_default_category(department_api, parent, category):
    ProfileCategory.objects.filter(default=True).update(default=False)
    category.default = True
    category.save(update_fields=["default"])
    parent.enabled = False
    parent.save(update_fields=["enabled"])
    data = create_payload(parent)
    if department_api.kind == "web":
        data["category_id"] = 0
    else:
        del data["category_id"]

    with patch("bkuser_core.departments.validators.logger.warning") as warning:
        response = department_api.post(data)

    assert response.status_code == 400
    assert response.data["code"] == "PARENT_DEPARTMENT_DISABLED"
    warning.assert_called_once()
    assert warning.call_args.args[-1]["category_id"] == category.pk


def test_permission_denial_precedes_parent_state_validation(
    department_api, parent, category, monkeypatch, settings
):
    settings.ENABLE_IAM = True
    parent.enabled = False
    parent.save(update_fields=["enabled"])
    before = department_snapshot(category)
    permission_check = Mock(side_effect=IAMPermissionDenied(extra_info={"reason": "denied"}))
    if department_api.kind == "web":
        monkeypatch.setattr("bkuser_core.bkiam.permissions.IAMHelper", Mock())
        monkeypatch.setattr(
            "bkuser_core.api.web.department.views.Permission.allow_category_action", permission_check
        )
    else:
        monkeypatch.setattr(DepartmentViewSet, "check_object_permissions", permission_check)

    with patch("bkuser_core.departments.validators.logger.warning") as warning:
        response = department_api.post(create_payload(parent))

    assert response.status_code == 403
    assert response.data == {"code": "PERMISSION_DENIED", "detail": {"reason": "denied"}}
    permission_check.assert_called_once()
    warning.assert_not_called()
    assert department_snapshot(category) == before
    post_department_create.send.assert_not_called()


@pytest.mark.parametrize("operation", ["create", "enable"])
@pytest.mark.parametrize("raw", [False, True], ids=["ee", "raw"])
def test_unexpected_write_error_uses_existing_global_handler(
    department_api, parent, category, monkeypatch, operation, raw
):
    if operation == "enable":
        Department.objects.create(
            name="测试子组织", parent=parent, category_id=category.pk, enabled=False
        )
    before = department_snapshot(category)
    failure = RuntimeError("模拟组织写入失败")
    if operation == "create":
        monkeypatch.setattr(Department.objects, "create", Mock(side_effect=failure))
    else:
        monkeypatch.setattr(Department, "enable", Mock(side_effect=failure))
    data = create_payload(parent, unrelated_secret="must-not-be-logged")

    with (
        patch("bkuser_core.common.exception_handler.logger.exception") as exception,
        patch("bkuser_core.common.exception_handler.capture_exception") as capture,
    ):
        if raw:
            # 现有 raw 未知异常处理返回 None，DRF 继续抛出原异常；本次不改变该行为。
            with pytest.raises(RuntimeError) as raised:
                department_api.post(data, raw=True)
            assert raised.value is failure
        else:
            response = department_api.post(data, raw=False)
            assert response.status_code == 200
            assert response.data == {
                "result": False,
                "data": None,
                "code": -1,
                "message": UNKNOWN_ERROR_HINT,
            }

    exception.assert_called_once()
    detail = exception.call_args.args[-1]
    assert detail["request_id"] == REQUEST_ID
    assert "department_creation" not in detail
    assert "must-not-be-logged" not in str(exception.call_args)
    capture.assert_called_once_with(failure)
    assert department_snapshot(category) == before
    post_department_create.send.assert_not_called()


@pytest.mark.parametrize("raw", [False, True], ids=["ee", "raw"])
def test_programming_error_keeps_generic_response_and_log(department_api, parent, category, monkeypatch, raw):
    before = department_snapshot(category)
    failure = ProgrammingError("模拟组织 SQL 执行失败")
    monkeypatch.setattr(Department.objects, "create", Mock(side_effect=failure))
    data = create_payload(parent)

    with (
        patch("bkuser_core.common.exception_handler.logger.exception") as exception,
        patch("bkuser_core.common.exception_handler.capture_exception") as capture,
    ):
        response = department_api.post(data, raw=raw)

    if raw:
        assert response.status_code == 400
        assert response.data == {"code": "PROGRAMMING_ERROR", "detail": UNKNOWN_ERROR_HINT}
        exception.assert_called_once_with("occur some programming errors")
        capture.assert_not_called()
    else:
        assert response.status_code == 200
        assert response.data == {
            "result": False,
            "data": None,
            "code": -1,
            "message": UNKNOWN_ERROR_HINT,
        }
        exception.assert_called_once()
        assert "department_creation" not in exception.call_args.args[-1]
        capture.assert_called_once_with(failure)
    assert department_snapshot(category) == before
    post_department_create.send.assert_not_called()
