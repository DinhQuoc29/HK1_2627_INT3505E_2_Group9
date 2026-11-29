"""Hợp đồng OpenAPI: spec hợp lệ, mọi route đã cài đặt đều được mô tả, và phần Accounts khớp 100%."""
import pathlib

import pytest
import yaml
from openapi_spec_validator import validate

from app import create_app

SPEC_PATH = pathlib.Path(__file__).resolve().parent.parent / "openapi.yaml"
IMPLEMENTED_TAGS = {"users", "auth", "shops", "admin", "sellers", "catalog", "cart", "checkouts", "orders", "recommendations", "inventory", "events", "reviews", "catalog-v2"}
IMPLEMENTED_PAYMENT_ROUTES = {("get", "/api/v1/checkouts/{checkout_id}/payment")}
HTTP = {"get", "post", "put", "patch", "delete"}


@pytest.fixture(scope="module")
def spec():
    return yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def implemented():
    # Route thật của ứng dụng (lấy từ lược đồ FastAPI sinh từ code, không phải openapi.yaml viết tay).
    paths = create_app().openapi()["paths"]
    return {(m, path) for path, item in paths.items() if path.startswith(("/api/v1/", "/api/v2/")) for m in item if m in HTTP}


def _documented(spec, only_tags=None):
    return {
        (m, path)
        for path, item in spec["paths"].items()
        for m, op in item.items()
        if m in HTTP and (only_tags is None or set(op.get("tags", [])) & only_tags)
    }


def test_spec_is_valid_openapi(spec):
    validate(spec)


def test_every_implemented_route_is_documented(spec, implemented):
    assert implemented - _documented(spec) == set()


def test_documented_routes_of_implemented_modules_exist(spec, implemented):
    assert (_documented(spec, IMPLEMENTED_TAGS) | IMPLEMENTED_PAYMENT_ROUTES) - implemented == set()


def test_error_responses_are_problem_json(spec):
    for path, item in spec["paths"].items():
        for m, op in item.items():
            if m not in HTTP:
                continue
            for code, resp in op["responses"].items():
                if code.startswith(("4", "5")) and "$ref" not in resp:
                    assert "application/problem+json" in resp.get("content", {}), f"{m} {path} {code}"


def test_spec_has_no_duplicate_keys():
    """PyYAML âm thầm ghi đè khóa trùng (vd. hai schema cùng tên) — chặn từ CI."""
    class StrictLoader(yaml.SafeLoader):
        pass

    def construct_mapping(loader, node, deep=False):
        keys = [loader.construct_object(k, deep=deep) for k, _ in node.value]
        dupes = {k for k in keys if keys.count(k) > 1}
        assert not dupes, f"Khóa trùng trong openapi.yaml: {dupes} (dòng {node.start_mark.line + 1})"
        return yaml.SafeLoader.construct_mapping(loader, node, deep)

    StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, construct_mapping)
    yaml.load(SPEC_PATH.read_text(encoding="utf-8"), Loader=StrictLoader)


def test_deprecated_operations_document_sunset_headers(spec):
    for path, item in spec["paths"].items():
        for m, op in item.items():
            if m in HTTP and op.get("deprecated"):
                headers = op["responses"]["200"].get("headers", {})
                assert {"Deprecation", "Sunset", "Link"} <= set(headers), f"{m} {path}"
