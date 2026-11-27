import pickle
from copy import copy, deepcopy
from dataclasses import replace

import pytest

from iikocloud.config_reader import MethodRateLimitsSettings
from iikocloud.mixins._base import MethodRateLimits
from iikocloud.mixins._generated_limits import GeneratedRateSettings
from iikocloud.rate_limiter import RateLimitConfig

pytestmark = pytest.mark.unit


def legacy_configuration() -> dict[str, dict[str, int]]:
    legacy = (
        MethodRateLimitsSettings.model_fields.keys() - GeneratedRateSettings.model_fields
    )
    return {name: {"max_requests": 1, "time_window_seconds": 60} for name in legacy}


@pytest.mark.parametrize("explicit", [False, True])
def test_global_limit_keeps_old_configuration(explicit: bool) -> None:
    configured = legacy_configuration()
    manual = {name: RateLimitConfig(1, 60) for name in configured}
    if explicit:
        configured["create_employee_schedule"] = {
            "max_requests": 1,
            "time_window_seconds": 1,
        }
        manual["create_employee_schedule"] = RateLimitConfig(1, 1)
    settings = MethodRateLimitsSettings.model_validate(configured)
    expected = 1 if explicit else 60
    assert settings.compute_global_limit().time_window_seconds == expected
    assert (
        MethodRateLimits.from_settings(settings).compute_global_limit().time_window_seconds
        == expected
    )
    assert MethodRateLimits(**manual).compute_global_limit().time_window_seconds == expected


@pytest.mark.parametrize("window", [None, 1, 12], ids=["implicit", "assigned", "mutated"])
def test_global_limit_survives_settings_serialization(window: int | None) -> None:
    settings = MethodRateLimitsSettings.model_validate(legacy_configuration())
    if window == 1:
        settings.create_employee_schedule = settings.create_employee_schedule
    elif window is not None:
        settings.create_employee_schedule.time_window_seconds = window

    restored_settings = (
        MethodRateLimitsSettings.model_validate(settings.model_dump()),
        MethodRateLimitsSettings.model_validate_json(settings.model_dump_json()),
        MethodRateLimitsSettings.model_validate(settings.model_dump(exclude_unset=True)),
        settings.model_copy(deep=True),
    )
    for restored in restored_settings:
        assert restored.compute_global_limit().time_window_seconds == (window or 60)
        runtime = MethodRateLimits.from_settings(restored)
        assert runtime.compute_global_limit() == RateLimitConfig(1, window or 60)


@pytest.mark.parametrize("window", [None, 1, 12], ids=["implicit", "assigned", "changed"])
def test_global_limit_survives_runtime_copy_and_pickle(window: int | None) -> None:
    settings = MethodRateLimitsSettings.model_validate(legacy_configuration())
    limits = MethodRateLimits.from_settings(settings)
    if window == 1:
        limits.create_employee_schedule = limits.create_employee_schedule
    elif window is not None:
        limits.create_employee_schedule = RateLimitConfig(1, window)

    restored_limits = (
        limits,
        copy(limits),
        deepcopy(limits),
        replace(limits),
        pickle.loads(pickle.dumps(limits)),
    )
    for restored in restored_limits:
        assert restored.compute_global_limit() == RateLimitConfig(1, window or 60)
        assert restored.create_employee_schedule == RateLimitConfig(1, window or 1)


def test_class_default_passed_to_constructor_is_an_explicit_limit() -> None:
    legacy = {name: RateLimitConfig(1, 60) for name in legacy_configuration()}
    limits = MethodRateLimits(
        **legacy, create_employee_schedule=MethodRateLimits.create_employee_schedule
    )
    assert limits.compute_global_limit() == RateLimitConfig(1, 1)
    assert replace(limits).compute_global_limit() == RateLimitConfig(1, 1)


def test_preexisting_pickled_settings_get_the_new_per_method_defaults() -> None:
    settings = MethodRateLimitsSettings.model_validate(legacy_configuration())
    # The 0.5 pickle has only legacy fields in the Pydantic model's instance state.
    for name in GeneratedRateSettings.model_fields:
        delattr(settings, name)
    restored = pickle.loads(pickle.dumps(settings))
    assert restored.create_employee_schedule.time_window_seconds == 1
    assert MethodRateLimits.from_settings(restored).compute_global_limit() == (
        RateLimitConfig(1, 60)
    )


def test_serialization_schema_still_describes_existing_rate_fields() -> None:
    schema = MethodRateLimitsSettings.model_json_schema(mode="serialization")
    assert "auth" in schema["properties"]


def test_frozen_settings_can_still_be_saved() -> None:
    class FrozenSettings(MethodRateLimitsSettings, frozen=True):
        pass

    settings = FrozenSettings.model_validate(legacy_configuration())
    restored = FrozenSettings.model_validate_json(settings.model_dump_json())
    assert restored.compute_global_limit().time_window_seconds == 60
