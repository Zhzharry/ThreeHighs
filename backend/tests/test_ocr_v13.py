"""Real model and rasterizer, including table reconstruction and human review."""

import pytest

from report_samples import ROWS, raster, scanned, sheet
from test_reports import auth, client, upload  # noqa: F401
from app.services import report_files


@pytest.mark.parametrize(
    "filename,make",
    [
        ("image.png", raster),
        ("side.jpg", lambda: raster(rotation=90, fmt="JPEG")),
        ("digital.pdf", sheet),
        ("overlay.pdf", lambda: scanned(same_page=True)),
        ("tilt.png", lambda: raster(rotation=5)),
        ("upside.webp", lambda: raster(rotation=180, fmt="WEBP")),
        ("scan.pdf", scanned),
        ("mixed.pdf", lambda: scanned(mixed=True, blank=True, header=True)),
    ],
)
def test_report_path(client, filename, make):
    url = upload(client, make(), filename)
    assert (
        client.post(url + "/recognize", headers={"Authorization": auth(2)}).status_code
        == 404
    )
    data = client.post(url + "/recognize").json["data"]
    assert data["status"] == "review_pending", data
    rows = client.get(url + "/indicators").json["data"]
    expected = (["5.48"] if filename in ("mixed.pdf", "overlay.pdf") else []) + [
        r[1] for r in ROWS
    ]
    assert [item["value"] for item in rows] == expected, rows
    assert [item["status"] for item in rows[-3:]] == ["high", "normal", "normal"], rows
    assert all(item["unit"] == "mmol/L" for item in rows[-3:]), rows
    info = client.get(url).json["data"]
    notes = info["extraction_notes"]
    assert data["extraction_notes"] == notes
    assert (info["confidence"] is None) == (filename == "digital.pdf")
    if filename == "mixed.pdf":
        assert (
            len(notes) == 3
            and "文字层" in notes[0]
            and "OCR" in notes[1]
            and "补录" in notes[2]
        )
    alerts = "/api/v1/alerts?date=" + info["report_date"]
    assert not client.get(alerts).json["data"]
    assert (
        client.patch(url, json={"action": "confirm"}).json["data"]["status"]
        == "completed"
    )
    assert client.get(url).json["data"]["extraction_notes"] == notes
    alert = client.get(alerts).json["data"]
    assert len(alert) == 1 and "7.32" in alert[0]["description"]
    assert not client.get(alerts, headers={"Authorization": auth(2)}).json["data"]
    assert client.delete(url).status_code == 200
    assert not client.get(alerts).json["data"]


def test_scan_limit(client, monkeypatch):
    monkeypatch.setattr(report_files, "MAX_SCANS", 0)
    url = upload(client, scanned(), "s.pdf")
    result = client.post(url + "/recognize").json["data"]
    assert result["status"] == "failed" and "拆分" in result["message"]
    assert not client.get(url + "/indicators").json["data"]


def test_blank_photo(client):
    url = upload(client)
    assert client.post(url + "/recognize").json["data"]["status"] == "failed"
    assert not client.get(url + "/indicators").json["data"]


@pytest.mark.parametrize("value,expected", [("4.86", "normal"), ("8.53", "high")])
def test_different_values_are_read_from_pixels(client, value, expected):
    data = raster(sheet([("空腹血糖", value, "mmol/L", "3.9-6.1")]))
    url = upload(client, data, "different.png")
    response = client.post(url + "/recognize").json["data"]
    assert response["status"] == "review_pending", response
    [item] = client.get(url + "/indicators").json["data"]
    assert (item["value"], item["status"]) == (value, expected)


def test_multi_scan_page_boundaries(client):
    import fitz

    with fitz.open() as doc:
        for row in [ROWS[0], ROWS[2]]:
            page = doc.new_page(width=620, height=380)
            page.insert_image(page.rect, stream=raster(sheet([row])))
        data = doc.tobytes(deflate=True)
    url = upload(client, data, "two_scans.pdf")
    response = client.post(url + "/recognize").json["data"]
    assert response["status"] == "review_pending", response
    assert len(response["extraction_notes"]) == 2
    rows = client.get(url + "/indicators").json["data"]
    assert [r["value"] for r in rows] == ["7.32", "1.28"]
