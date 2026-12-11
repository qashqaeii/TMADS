"""Single interpretation of database-backed periodic-task expiry."""


def expiry_seconds(entry):
    options = entry.get("options", {})
    if "expires" in options:
        raise ValueError("DatabaseScheduler requires expire_seconds, not expires")
    value = options.get("expire_seconds")
    if value is not None and (type(value) is not int or value <= 0):
        raise ValueError("expire_seconds must be a positive integer or omitted")
    return value
