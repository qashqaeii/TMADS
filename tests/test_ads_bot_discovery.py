from apps.telegram_ads.services.telegram_bot_discovery import parse_response

def test_ads_response_is_sanitized_and_deduplicated():
    row = {"username": "ExampleVPNBot", "name": "<b>VPN</b>", "photo": '<img src="https://cdn4.telesco.pe/file/a.jpg">', "cb_item": "<span>11,726 monthly users</span>", "val": "private"}
    result = parse_response({"ok": True, "bots": [row, row]})
    assert len(result) == 1
    assert result[0].title == "VPN"
    assert result[0].monthly_users == 11726
    assert result[0].photo_url.startswith("https://")
    assert result[0].reasons == ("telegram",)

def test_invalid_response_is_not_empty_success():
    assert parse_response({"ok": False}) is None
    assert parse_response({"ok": True, "bots": []}) == []
