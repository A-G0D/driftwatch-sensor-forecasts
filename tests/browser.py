"""Run against a local python app.py instance. Requires Playwright and Chromium."""

import json
import shutil
import sys
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

root = Path(__file__).resolve().parents[1]
url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
    page = browser.new_page(
        viewport={"width": 1360, "height": 1000}, accept_downloads=True
    )
    page.set_default_timeout(6000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on(
        "console",
        lambda m: (
            errors.append(m.text) if m.type == "error" and "422" not in m.text else None
        ),
    )
    page.goto(url)
    loc = page.locator
    expect(loc("#title")).to_have_text("Pump station")
    expect(loc("#metrics")).to_contain_text("1.579")
    expect(loc("#events tbody tr")).to_have_count(23)
    loc("#events tbody button").nth(1).click()
    expect(loc("#events tbody tr").nth(1)).to_have_class("picked")
    loc("#heat").click(position={"x": 220, "y": 30})
    expect(loc("#sensor")).to_have_value("1")
    loc("#trace").press("ArrowRight")
    loc('[data-range="48"]').click()
    expect(loc("#extent")).to_contain_text("48 steps")
    loc("#pan").press("Home")
    loc("#reset").click()
    box = loc("#trace").bounding_box()
    page.mouse.move(box["x"] + 140, box["y"] + 40)
    page.mouse.down()
    page.mouse.move(box["x"] + 395, box["y"] + 40, steps=4)
    page.mouse.up()
    expect(loc("#pan")).to_be_visible()
    loc('[data-tab="forecast"]').click()
    expect(loc("#futureTable tbody tr")).to_have_count(6)
    loc('[data-tab="evaluation"]').click()
    expect(loc("#evaluation")).to_contain_text("55.6%")
    expect(loc("#evaluation")).to_contain_text("Rolling score")
    expect(loc("#evaluation")).to_contain_text("43.5%")
    loc("#sample").select_option("drift")
    expect(loc("#title")).to_have_text("Drift & flatline")
    loc("#events tr").filter(has_text="Flatline").first.click()
    expect(loc("#inspector")).to_contain_text("Flatline")
    loc('[data-tab="evaluation"]').click()
    expect(loc("#evaluation")).to_contain_text("76.1%")
    loc("#sample").select_option("beijing")
    expect(loc("#title")).to_have_text("Beijing air quality")
    loc("#sensor").select_option("0")
    expect(loc("#metrics")).to_contain_text("46.023")
    loc("#import").click()
    loc("#file").set_input_files(
        {"name": "broken.csv", "mimeType": "text/csv", "buffer": b"time,x\nbad,1"}
    )
    loc("#submit").click()
    expect(loc("#formerror")).to_contain_text("Row 2")
    expect(loc("#title")).to_have_text("Beijing air quality")
    sample = root / "data/drift.csv"
    loc("#file").set_input_files(sample)
    loc("#submit").click()
    expect(loc("#title")).to_have_text("drift.csv")
    loc("#setup").click()
    loc("[name=horizon]").fill("3")
    loc("[name=threshold]").fill("5")
    loc("#submit").click()
    expect(loc("#metrics")).to_contain_text("3 steps")
    with page.expect_download() as dl:
        loc("#export").click()
    with zipfile.ZipFile(dl.value.path()) as z:
        assert z.read("input.csv") == sample.read_bytes()
        report = json.loads(z.read("evaluation.json"))
        assert len(report["future"]) == 3
        assert report["settings"]["threshold"] == 5
        assert report["detection"]["tp"] > report["residual_detection"]["tp"]
        assert b"Flatline" in z.read("points.csv")
        assert report["metrics"][0]["width"] != report["metrics"][0]["fixed"]["width"]
        print("Browser export", report["sha256"], report["detection"])
    page.set_viewport_size({"width": 390, "height": 844})
    for tab in ("forecast", "evaluation", "investigate"):
        loc(f'[data-tab="{tab}"]').click()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), tab
    # Saturate every test tick to check bounded rendering at the input limit.
    start = datetime(2025, 1, 1)
    raw = "timestamp,A\n" + "".join(
        f"{(start + timedelta(hours=i)).isoformat()},{1 if i < 9000 else 20}\n"
        for i in range(12000)
    )
    loc("#import").click()
    loc("#file").set_input_files(
        {"name": "large.csv", "mimeType": "text/csv", "buffer": raw.encode()}
    )
    loc("#submit").click()
    expect(loc("#flagcount")).to_have_text("2995")
    expect(loc("#events tbody tr")).to_have_count(50)
    loc("#more").click()
    expect(loc("#pageLabel")).to_have_text("51–100 of 2995")
    loc("#events tbody button").first.click()
    expect(loc("#events tbody tr").first).to_have_class("picked")
    loc("#sort").select_option("new")
    expect(loc("#pageLabel")).to_have_text("1–50 of 2995")
    assert not errors, errors
    browser.close()
    print("Chromium smoke passed")
