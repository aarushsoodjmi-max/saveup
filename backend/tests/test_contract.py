"""App <-> backend contract checks (Phase 2).

The Flutter app is hand-written, so these tests read its source and fail CI
when it drifts from the backend: enum values, endpoint paths, and the JSON
keys its models read from each response.
"""

import re
from pathlib import Path

import pytest

from app.core import enums
from app.main import app

APP_LIB = Path(__file__).resolve().parents[2] / "app" / "lib"

pytestmark = pytest.mark.skipif(not APP_LIB.exists(), reason="Flutter app source not present")


def _dart(path: str) -> str:
    return (APP_LIB / path).read_text(encoding="utf-8")


# --- enums ---------------------------------------------------------------------------

ENUM_MAP = {
    "withdrawalReasons": enums.WithdrawalReason,
    "lockTypes": enums.LockType,
    "goalStatuses": enums.GoalStatus,
    "withdrawalStatuses": enums.WithdrawalStatus,
    "transactionTypes": enums.TransactionType,
    "transactionStatuses": enums.TransactionStatus,
    "paymentOrderStatuses": enums.PaymentOrderStatus,
}


def _dart_lists() -> dict[str, list[str]]:
    source = _dart("core/constants/api_enums.dart")
    found = {}
    for name, body in re.findall(r"static const (\w+) = \[(.*?)\];", source, flags=re.S):
        found[name] = re.findall(r"'([A-Z_]+)'", body)
    return found


def test_every_backend_enum_is_mirrored_in_the_app():
    assert set(_dart_lists()) == set(ENUM_MAP)


@pytest.mark.parametrize("name", sorted(ENUM_MAP))
def test_app_enum_values_match_the_backend(name):
    assert set(_dart_lists()[name]) == {member.value for member in ENUM_MAP[name]}


def test_withdrawal_screen_only_offers_codes_the_backend_accepts():
    codes = re.findall(r"\('([A-Z_]+)', '", re.search(r"const _reasons = \[(.*?)\];", _dart("features/deposit/withdrawal_screen.dart"), re.S).group(1))
    assert codes and set(codes) <= {r.value for r in enums.WithdrawalReason}


def test_withdrawal_screen_default_reason_is_valid():
    default = re.search(r"String _reason = '([A-Z_]+)'", _dart("features/deposit/withdrawal_screen.dart")).group(1)
    assert default in {r.value for r in enums.WithdrawalReason}


def test_lock_types_used_in_screens_exist():
    used = set(re.findall(r"\('([A-Z]+)', '[A-Za-z ]+ Lock'", _dart("features/goals/create_goal_screen.dart")))
    assert used == {lock.value for lock in enums.LockType}


# --- endpoints -----------------------------------------------------------------------


def _app_endpoints() -> dict[str, str]:
    """name -> path template, e.g. goalWithdraw -> /api/v1/goals/{id}/withdraw"""
    source = _dart("core/constants/api_constants.dart")
    endpoints = {}
    for name, template in re.findall(r"static const (\w+) = '([^']+)';", source):
        endpoints[name] = template
    for name, template in re.findall(r"static String (\w+)\(String \w+\) =>\s*'([^']+)';", source):
        endpoints[name] = template
    resolved = {}
    for name, template in endpoints.items():
        path = template.replace("$prefix", "/api/v1")
        path = re.sub(r"\$\w+", "{param}", path)
        resolved[name] = path
    return {k: v for k, v in resolved.items() if k != "prefix" and v.startswith("/api/v1")}


def _normalize(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "{param}", path)


def test_every_endpoint_the_app_calls_exists_on_the_backend():
    served = {_normalize(path) for path in app.openapi()["paths"]}
    missing = {name: path for name, path in _app_endpoints().items() if _normalize(path) not in served}
    assert not missing, f"App calls endpoints the backend does not serve: {missing}"


def test_the_app_no_longer_calls_the_removed_endpoints():
    paths = set(_app_endpoints().values())
    assert not any(p.endswith("/payments/verify") for p in paths)
    assert not any(re.search(r"/withdrawals/\{param\}/(approve|reject)$", p) for p in paths)


# --- response models -----------------------------------------------------------------

MODEL_MAP = {
    "SendOtpResponse": "SendOTPResponse",
    "TokenPair": "TokenPair",
    "AuthResponse": "AuthResponse",
    "UserProfile": "UserProfile",
    "DashboardData": "DashboardResponse",
    "GoalModel": "GoalResponse",
    "TxnModel": "TransactionResponse",
    "PaymentOrder": "PaymentOrderResponse",
    "EmergencyContact": "EmergencyContactResponse",
    "WithdrawalModel": "WithdrawalResponse",
    "NotificationModel": "NotificationResponse",
    "AutoSavePlan": "AutoSavePlanResponse",
    "AppSettings": "SettingsResponse",
    "SessionModel": "SessionResponse",
    "DeletionStatus": "DeletionStatus",
    "AppConfig": "AppConfig",
}


def _dart_model_keys() -> dict[str, set[str]]:
    source = _dart("models/api_models.dart")
    keys = {}
    for match in re.finditer(r"^class (\w+)[^{]*\{(.*?)(?=^class |\Z)", source, flags=re.S | re.M):
        keys[match.group(1)] = set(re.findall(r"\bj\['([a-z_0-9]+)'\]", match.group(2)))
    return keys


@pytest.mark.parametrize(("dart_class", "schema"), sorted(MODEL_MAP.items()))
def test_app_models_only_read_fields_the_backend_sends(dart_class, schema):
    schemas = app.openapi()["components"]["schemas"]
    assert schema in schemas, f"{schema} is not an OpenAPI schema"
    sent = set(schemas[schema]["properties"])
    read = _dart_model_keys()[dart_class]
    assert read, f"no fields parsed for {dart_class}"
    assert read <= sent, f"{dart_class} reads {sorted(read - sent)} but {schema} does not send them"


def test_every_modelled_class_is_covered():
    unmapped = set(_dart_model_keys()) - set(MODEL_MAP) - {"Paginated"}
    assert not unmapped, f"add these Dart models to MODEL_MAP: {sorted(unmapped)}"
