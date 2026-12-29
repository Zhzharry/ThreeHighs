import pytest
from app.services.table_layout import ROOT
from report_samples import raster
from test_reports import client as client  # noqa: PLC0414 - local pytest fixture
from test_reports import upload


def test_real_layout(client, monkeypatch):
    if not (ROOT / "models/pp/inference.json").exists():
        pytest.skip("run tools/prepare_models.py first")
    url = upload(client, raster(), "check.png")
    result = client.post(url + "/recognize").json["data"]
    assert "PaddleOCR" in str(result["extraction_notes"]), result
    assert len(client.get(url + "/indicators").json["data"]) == 3
    monkeypatch.setenv("ENABLE_TABLE_OCR", "0")
    url = upload(client, raster(), "check2.png")
    result = client.post(url + "/recognize").json["data"]
    assert "PaddleOCR" not in str(result["extraction_notes"])
    assert len(client.get(url + "/indicators").json["data"]) == 3
