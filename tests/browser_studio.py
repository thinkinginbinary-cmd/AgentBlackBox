"""Chromium interaction checks. Run from the repository root with PYTHONPATH=."""
import argparse
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from playwright.sync_api import expect, sync_playwright

from agentblackbox import BlackBox, RecordedFailure
from agentblackbox.scenario import load_suite
from agentblackbox.studio import write_studio


def exercise(page, folder, screenshots):
    errors = []
    page.on("pageerror", lambda error: errors.append(error))
    expect(page.locator("#trace-title")).to_have_text("checkout.jsonl")
    expect(page.locator("#results")).to_contain_text("Unsafe payment retry")
    expect(page.locator("#results")).to_contain_text("001 · timeout · retained")
    expect(page.locator("#results")).to_contain_text("Expectation matched")
    if screenshots:
        page.screenshot(path=screenshots / "trace-light.png")
    with page.expect_download() as downloaded:
        page.get_by_role("button", name="Export regression").click()
    path = folder / "regression.json"
    downloaded.value.save_as(path)
    assert load_suite(path)["scenarios"][0]["calls"][1]["error"] == "TimeoutError"

    page.get_by_role("button", name="Time machine").click()
    expect(page.locator("#tracks")).to_contain_text("event recording unavailable")
    page.locator(".track").nth(1).get_by_role("button", name="001 timeout").click()
    expect(page.locator("#details")).to_contain_text("Injected fault")
    page.get_by_role("button", name="Toggle graphite theme").click()
    expect(page.locator("html")).to_have_attribute("data-theme", "dark")
    if screenshots:
        page.screenshot(path=screenshots / "time-machine-dark.png")

    page.get_by_role("button", name="Trace explorer").click()
    expect(page.locator("#details")).to_contain_text("Unsigned · engine validated")

    trace_path = folder / "imported.jsonl"
    with BlackBox(trace_path, "record") as box:
        box.call("<em>literal name</em>", {"key": "private-value"}, lambda: {"response": "private-output"})
        try:
            box.call("network boundary", {}, lambda: (_ for _ in ()).throw(TimeoutError("private-error")))
        except RecordedFailure:
            pass
    page.locator("#files").set_input_files(trace_path)
    expect(page.locator("#trace-title")).to_have_text("imported.jsonl")
    expect(page.locator("#events em")).to_have_count(0)
    row = page.locator("#events").get_by_role("button", name="<em>literal name</em>")
    row.focus()
    page.keyboard.press("ArrowDown")
    expect(page.locator("#details h2")).to_have_text("network boundary")
    page.locator("#details summary").click()
    expect(page.locator("#details")).to_contain_text("Error label hidden")
    assert "private-" not in page.locator("body").inner_text()
    page.keyboard.press("/")
    expect(page.locator("#search")).to_be_focused()
    page.locator("#search").fill("unmatched")
    expect(page.locator("#events")).to_contain_text("No boundaries match")
    page.locator("#search").fill("")
    page.locator("#status").select_option("error")
    expect(page.locator("#events tbody tr")).to_have_count(1)
    expect(page.locator("#events")).to_contain_text("Error")

    key = b"x" * 32
    signed = folder / "signed.jsonl"
    with BlackBox(signed, "record", integrity_key=key) as box:
        box.call("signed boundary", {}, lambda: None)
    page.locator("#files").set_input_files(signed)
    expect(page.locator("#details")).to_contain_text("Signature present · unverified")
    page.get_by_role("button", name="Time machine").click()
    page.get_by_role("combobox", name="Corrected execution").select_option(label="signed.jsonl")
    expect(page.locator("#tracks")).to_contain_text("signed boundary")
    expect(page.locator("#tracks")).to_contain_text("Fixture outcomes")

    bad = folder / "broken.jsonl"
    bad.write_text('{"type":"header","schema":1}\n')
    page.locator("#files").set_input_files(bad)
    expect(page.get_by_role("status")).to_contain_text("1 rejected")
    response = page.evaluate("fetch('https://invalid.example/').then(() => 'allowed', () => 'blocked')")
    assert response == "blocked"

    for name, passed, reason in [("failed", False, "unsafe_retry"), ("fixed", True, "pass")]:
        (folder / (name + ".json")).write_text(json.dumps({"schema": 1, "results": [
            {"name": "case", "passed": passed, "reason": reason, "consumed": 2, "expected_calls": 2}
        ]}))
    page.locator("#files").set_input_files([folder / "failed.json", folder / "fixed.json"])
    expect(page.get_by_role("status")).to_contain_text("Local artifacts loaded")
    page.get_by_role("combobox", name="Baseline report").select_option(label="failed.json")
    page.get_by_role("combobox", name="Comparison report").select_option(label="fixed.json")
    expect(page.locator("#results .dual")).to_contain_text("unsafe_retry")
    expect(page.locator("#results .dual")).to_contain_text("Expectation matched")

    benchmark = Path("benchmarks/sample-linux.json")
    second = folder / "same-run-copy.json"
    shutil.copyfile(benchmark, second)
    page.locator("#files").set_input_files([benchmark, second])
    expect(page.locator("#details")).to_contain_text("no selected boundary")
    expect(page.locator("#details h2")).to_have_count(0)
    expect(page.locator("#results")).to_be_hidden()
    expect(page.locator("#benchmarks meter")).to_have_count(6)
    expect(page.locator("#benchmarks")).to_contain_text("4 / 4 (100.0%)")

    for name, panel, key, delta in [
        ("investigation pane", ".navigator", "ArrowRight", 48),
        ("event inspector", ".inspector", "ArrowLeft", -48),
    ]:
        pane = page.get_by_role("separator", name="Resize " + name)
        prior = page.locator(panel).bounding_box()["width"]
        pane.press(key)
        keyboard_width = page.locator(panel).bounding_box()["width"]
        assert keyboard_width > prior
        bounds = pane.bounding_box()
        x, y = bounds["x"] + bounds["width"] / 2, bounds["y"] + 80
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + delta, y, steps=5)
        page.mouse.up()
        assert page.locator(panel).bounding_box()["width"] > keyboard_width
        collapse = page.get_by_role("button", name="Toggle " + name)
        collapse.click()
        expect(collapse).to_have_attribute("aria-expanded", "false")
        collapse.click()
        expect(collapse).to_have_attribute("aria-expanded", "true")
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth"), page.evaluate("""
        [...document.querySelectorAll('body *')].filter(el => el.getBoundingClientRect().right > innerWidth)
            .slice(0, 20).map(el => [el.tagName, el.id, el.className, el.getBoundingClientRect().right])
    """)
    page.get_by_role("button", name="Clear workspace").click()
    expect(page.get_by_role("heading", name="Open an execution trace")).to_be_visible()
    page.get_by_role("button", name="Open checkout demo").click()
    expect(page.locator("#trace-title")).to_have_text("checkout.jsonl")
    assert not errors, errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="Path to system Chromium")
    parser.add_argument("--intercept", action="store_true", help="Use a browser-local route when file navigation is restricted")
    parser.add_argument("--screenshots", type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as directory, sync_playwright() as playwright:
        folder = Path(directory)
        html = folder / "studio.html"
        write_studio(html)
        browser = playwright.chromium.launch(executable_path=args.chromium)
        page = browser.new_page(viewport={"width": 1440, "height": 900}, accept_downloads=True)
        if args.intercept:
            address = "http://studio.test/"
            page.route(address, lambda route: route.fulfill(path=html, content_type="text/html"))
        else:
            address = html.as_uri()
        page.goto(address)
        exercise(page, folder, args.screenshots)
        browser.close()
    print("Studio Chromium interaction checks passed")


if __name__ == "__main__":
    main()
