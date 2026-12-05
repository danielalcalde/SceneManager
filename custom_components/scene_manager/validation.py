"""JSON-safe validation for persisted configuration and schedule previews."""
import math
import voluptuous as vol
from homeassistant.helpers import config_validation as cv


def clock_time(value):
    """Validate a time while preserving its serializable string representation."""
    cv.time(value)
    return value


def finite_number(value):
    number = vol.Coerce(float)(value)
    if not math.isfinite(number):
        raise vol.Invalid("Expected a finite number")
    return number


SCENE_ID = vol.All(cv.entity_id, cv.entity_domain("scene"))
SCHEDULE_FIELDS = {
    vol.Required("start_type"): vol.In(("time", "sun", "bounded_sun")),
    vol.Optional("start_time", default="08:00"): clock_time,
    vol.Optional("start_sun_event", default="sunrise"): vol.In(("sunrise", "sunset")),
    vol.Optional("start_offset", default=0): vol.Coerce(int),
    vol.Optional("start_limit_type", default="none"): vol.In(("none", "earliest", "latest")),
    vol.Optional("start_limit_time", default="18:00"): clock_time,
}
SCHEDULE_SCHEMA = vol.Schema({**SCHEDULE_FIELDS, vol.Required("scene_id"): SCENE_ID}, extra=vol.ALLOW_EXTRA)
PREVIEW_SCHEMA = vol.Schema({**SCHEDULE_FIELDS, vol.Optional("scene_id"): vol.Any("", SCENE_ID)}, extra=vol.ALLOW_EXTRA)
VIRTUAL_LIGHT_SCHEMA = vol.Schema({
    vol.Optional("enabled", default=True): cv.boolean,
    vol.Optional("interpolation_enabled", default=False): cv.boolean,
    vol.Optional("double_trigger", default=False): cv.boolean,
    vol.Optional("double_trigger_delay", default=0.5): vol.All(finite_number, vol.Range(min=0, max=5)),
    vol.Optional("mapping", default=dict): {SCENE_ID: vol.All(finite_number, vol.Range(min=0, max=100))},
})
