"""Normalize quota windows by their actual duration, independently of API slot order."""

def quota_usage_facts(payload, observed_at):
    """Classify actual API window durations; primary is not always the 5h window."""
    limits = payload.get("rate_limit") or {}
    facts = {"usage_updated_at": observed_at, "quota_window_schema": 2}
    for name in ("hourly", "weekly"):
        facts.update({name + "_window_present": False, name + "_percentage": None,
                      name + "_reset_time": None, name + "_window_seconds": None})
    for key in ("primary_window", "secondary_window"):
        window = limits.get(key)
        if not isinstance(window, dict) or not window:
            continue
        duration = window.get("limit_window_seconds")
        name = {18000: "hourly", 604800: "weekly"}.get(duration) if isinstance(duration, (int, float)) and not isinstance(duration, bool) else None
        if name is None:
            # Unknown durations are not evidence for either supported allowance.
            for candidate in ("hourly", "weekly"):
                if facts[candidate + "_window_present"] is False:
                    facts[candidate + "_window_present"] = None
            continue
        used = window.get("used_percent")
        valid = isinstance(used, (int, float)) and not isinstance(used, bool) and 0 <= used <= 100
        facts[name + "_window_present"] = True
        facts[name + "_percentage"] = 100 - used if valid else None
        facts[name + "_reset_time"] = window.get("reset_at")
        facts[name + "_window_seconds"] = duration
    return facts
