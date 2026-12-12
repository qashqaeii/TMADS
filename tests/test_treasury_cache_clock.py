from datetime import timedelta
from unittest.mock import patch

import pytest
from django.utils import timezone
from apps.operations import treasury_cache


@pytest.mark.parametrize("age,ok,stale", [(-10,False,None),(0,True,False),(121,True,True),(3601,False,None)])
def test_snapshot_rejects_future_and_expired_timestamp(age,ok,stale):
    now = timezone.now()
    value = {"ok":True,"fetched_at":now-timedelta(seconds=age),"remaining":"1"}
    with patch.object(treasury_cache,"_key",return_value="test"), \
         patch.object(treasury_cache.cache,"get",return_value=value), \
         patch.object(treasury_cache.timezone,"now",return_value=now):
        report = treasury_cache.read_treasury()
    assert report["ok"] is ok
    assert report.get("stale") is stale
