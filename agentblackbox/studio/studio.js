"use strict";

const $ = (id) => document.getElementById(id);
const demo = JSON.parse($("demo-data").textContent);
const state = {artifacts: [], view: "trace", trace: null, selected: null, demo: false, faultTrack: null,
    tracks: [null, null, null], reports: [null, null]};
const limitBytes = 16 * 1024 * 1024;
const limitEvents = 10000;
const pageSize = 100;
let page = 0;

function node(tag, text, style) {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (style) el.className = style;
    return el;
}

function button(label, action, style) {
    const el = node("button", label, style);
    el.type = "button";
    el.addEventListener("click", action);
    return el;
}

function label(value) {
    return String(value).replace(/[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/g, "�").slice(0, 180);
}

function requireData(condition, message) {
    if (!condition) throw new Error(message);
}

const object = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const integer = (value) => Number.isSafeInteger(value) && value >= 0;
const count = (value) => integer(value) ? value : "Unavailable";
const number = (value) => typeof value === "number" && Number.isFinite(value) && value >= 0;
const named = (value) => typeof value === "string" && value.length > 0;
const keys = (value, names) => object(value) && Object.keys(value).length === names.length &&
    names.every(name => Object.hasOwn(value, name));

const shape = (value) => value === null ? "null" : Array.isArray(value) ? `Array · ${value.length} items` :
    object(value) ? `Object · ${Object.keys(value).length} fields` : typeof value;

function summaryEvent(event) {
    return {seq: event.seq, name: label(event.name), status: event.status, input: shape(event.input),
        result: event.status === "error" ? "Error label hidden" : shape(event.output)};
}

function parseTrace(text) {
    const records = [];
    for (let start = 0; start < text.length;) {
        requireData(records.length < limitEvents + 2, "Trace exceeds 10,000 boundaries.");
        const newline = text.indexOf("\n", start);
        const end = newline === -1 ? text.length : newline;
        records.push(text.slice(start, end));
        start = end + 1;
    }
    requireData(records.length >= 2 && records.length <= limitEvents + 2, "Trace is incomplete or exceeds 10,000 boundaries.");
    const header = JSON.parse(records[0]);
    requireData(keys(header, ["type", "schema"]) && header.type === "header" && [1, 2].includes(header.schema),
        "Unsupported trace header.");
    const footer = JSON.parse(records.at(-1));
    const fields = header.schema === 2 ? ["type", "count", "hmac_sha256"] : ["type", "count"];
    requireData(keys(footer, fields) && footer.type === "end" && footer.count === records.length - 2 &&
        (header.schema === 1 || (typeof footer.hmac_sha256 === "string" && /^[a-f0-9]{64}$/.test(footer.hmac_sha256))),
        "Trace footer is missing or inconsistent.");
    const events = [];
    for (let seq = 0; seq < records.length - 2; seq++) {
        const event = JSON.parse(records[seq + 1]);
        const failed = event?.status === "error";
        requireData(keys(event, ["type", "seq", "name", "input", "status", failed ? "error" : "output"]) &&
            event.type === "call" && event.seq === seq && named(event.name) &&
            (failed ? typeof event.error === "string" : event.status === "ok"), `Invalid boundary at sequence ${seq}.`);
        events.push(summaryEvent(event));
    }
    return {kind: "trace", schema: header.schema, events,
        integrity: header.schema === 2 ? "Signature present · unverified" : "Unsigned · structure checked"};
}

function parseJSON(text) {
    const data = JSON.parse(text);
    requireData(object(data) && data.schema === 1, "Unsupported artifact schema.");
    if (object(data.overhead) && object(data.reliability)) {
        const timings = data.overhead.median_wall_ns_per_call;
        requireData(object(timings) && ["direct", "record", "replay"].every(key => number(timings[key])),
            "Benchmark latency fields are malformed.");
        const hardware = data.hardware;
        return {kind: "benchmark", timings: {direct: timings.direct, record: timings.record, replay: timings.replay}, metrics: [
            ["Known defects detected", ratio(data.reliability.detected_defects, data.reliability.labeled_defects)],
            ["False positives", ratio(data.reliability.false_positives, data.reliability.negative_cases)],
            ["Seed / repeats / iterations", [data.seed, data.repeats, data.iterations].map(count).join(" / ")],
            ["Python", metadata(data.python)], ["Operating system", metadata(data.system)],
            ["Machine", metadata(data.machine)], ["CPU", metadata(hardware?.cpu)],
            ["Kernel", metadata(hardware?.kernel)], ["Logical CPUs", count(hardware?.logical_cpus)],
            ["CPU quota", metadata(hardware?.cpu_quota)], ["Memory limit (bytes)", metadata(hardware?.memory_limit)],
            ["Revision", metadata(data.revision)]
        ]};
    }
    if (Array.isArray(data.results)) {
        requireData(data.results.length > 0 && data.results.length <= limitEvents, "Report has no supported results.");
        const results = data.results.map(item => {
            requireData(object(item) && named(item.name) && typeof item.passed === "boolean" && named(item.reason) &&
                integer(item.expected_calls) && (item.consumed === null ||
                (integer(item.consumed) && item.consumed <= item.expected_calls)), "Malformed regression report.");
            return {name: label(item.name), caseId: item.name, passed: item.passed, reason: label(item.reason),
                consumed: item.consumed, expected_calls: item.expected_calls};
        });
        return {kind: "report", results};
    }
    if (Array.isArray(data.scenarios)) {
        requireData(data.scenarios.length > 0 && data.scenarios.length <= limitEvents, "Fixture has no supported cases.");
        const cases = data.scenarios.map(item => {
            requireData(object(item) && named(item.name) && Array.isArray(item.calls) && item.calls.length <= limitEvents &&
                keys(item.expect, ["output"]), "Malformed fixture case.");
            return {name: label(item.name), calls: item.calls.length, outputShape: shape(item.expect.output)};
        });
        return {kind: "fixture", cases};
    }
    throw new Error("Choose an AgentBlackBox benchmark, scenario fixture, report or JSONL trace.");
}

function metadata(value) {
    return typeof value === "string" && value !== "" ? label(value) : "Unavailable";
}

function ratio(value, total) {
    return integer(value) && integer(total) && total > 0 && value <= total
        ? `${value} / ${total} (${(100 * value / total).toFixed(1)}%)` : "Unavailable";
}

function info(rows) {
    const list = node("dl");
    for (const [term, value] of rows) {
        const pair = node("div");
        pair.append(node("dt", term), node("dd", value));
        list.append(pair);
    }
    return list;
}

function put(id, ...elements) {
    $(id).replaceChildren(...elements);
}

function message(text) {
    $("message").textContent = text;
}

function empty(text) {
    return node("p", text, "empty");
}

function view(name) {
    if (name !== state.view) {
        state.faultTrack = null;
        state.trackSelected = state.selected;
    }
    state.view = name;
    for (const button of document.querySelectorAll("[data-view]")) {
        const active = button.dataset.view === name;
        button.setAttribute("aria-pressed", active);
        $(button.dataset.view + "-view").hidden = !active;
    }
    render();
}

function activate(artifact) {
    if (artifact.kind === "trace") {
        state.trace = artifact;
        state.selected = artifact.events[0]?.seq ?? null;
        state.faultTrack = null;
        $("search").value = "";
        $("status").value = "all";
        page = 0;
        view("trace");
    } else if (artifact.kind === "benchmark") {
        view("bench");
    } else {
        state.activeEvidence = artifact;
        state.demoFinding = false;
        if (artifact.kind === "report" && !artifact.synthetic) state.reports[0] = artifact;
        view(state.view === "bench" ? "trace" : state.view);
    }
}

function addDemo() {
    if (!demo) return;
    state.artifacts = state.artifacts.filter(artifact => !artifact.synthetic);
    const trace = {kind: "trace", name: "checkout.jsonl", schema: 1, synthetic: true,
        events: demo.events.map(summaryEvent), integrity: "Unsigned · engine validated"};
    state.artifacts.unshift(trace,
        {kind: "fixture", name: "regression.json", synthetic: true, cases: []},
        {kind: "report", name: "defective report", synthetic: true, results: [demo.defective]},
        {kind: "report", name: "corrected report", synthetic: true, results: [demo.corrected]});
    state.trace = trace;
    state.activeEvidence = null;
    state.selected = demo.summary.remaining_mutations[0];
    state.faultTrack = null;
    state.tracks = [null, null, null];
    state.trackStart = 0;
    state.demo = true;
    page = 0;
    $("search").value = "";
    $("status").value = "all";
    view("trace");
    message("Synthetic checkout loaded · payloads hidden");
}

function renderNavigator() {
    $("project").textContent = state.demo ? "Simulated checkout" : "Local investigation";
    $("artifact-count").textContent = state.artifacts.length;
    const kinds = {trace: "Execution trace", report: "Replay report", fixture: "Scenario fixture", benchmark: "Benchmark run"};
    put("artifacts", ...state.artifacts.map(artifact => {
        const item = button("", () => activate(artifact), "artifact");
        item.setAttribute("aria-current", (state.view === "trace" && artifact === state.trace) ||
            artifact === state.activeEvidence || (state.view === "bench" && artifact.kind === "benchmark"));
        item.append(node("strong", artifact.name), node("small", (artifact.synthetic ? "Demo · " : "Imported · ") + kinds[artifact.kind]));
        return item;
    }));
    $("demo").hidden = !demo;
    $("demo-note").hidden = !demo;
    $("clear").disabled = state.artifacts.length === 0;
}

function filtered() {
    const query = $("search").value.toLowerCase().trim();
    const status = $("status").value;
    return (state.trace?.events ?? []).filter(event => (status === "all" || event.status === status) &&
        (!query || event.name.toLowerCase().includes(query) || String(event.seq).includes(query)));
}

function choose(event, focus = false) {
    state.selected = event.seq;
    state.faultTrack = null;
    const index = filtered().findIndex(item => item.seq === event.seq);
    if (index !== -1) page = Math.floor(index / pageSize);
    render();
    if (focus) $("events").querySelector('[aria-pressed="true"]')?.focus();
}

const seq = (index) => String(index).padStart(3, "0");

function ruler(title, detail) {
    const ribbon = node("div", null, "ruler");
    const heading = node("div", null, "ruler-head");
    heading.append(node("span", title), node("span", detail));
    ribbon.append(heading);
    return ribbon;
}

function renderTrace() {
    const trace = state.trace;
    $("trace-title").textContent = trace?.name ?? "Trace explorer";
    $("trace-context").textContent = trace?.synthetic ? "Demonstration / Original recording" : "Execution recording";
    $("trace-meta").textContent = trace ? `Schema ${trace.schema} · ${trace.events.length} boundaries` : "";
    $("search").disabled = $("status").disabled = !trace;
    if (!trace) {
        put("timeline");
        const prompt = node("div", null, "empty");
        prompt.append(node("h2", "Open an execution trace"), node("p", "Import a local AgentBlackBox JSONL recording to inspect its boundaries."));
        prompt.append(button("Import a trace", () => $("files").click()));
        put("events", prompt);
        return;
    }
    const events = filtered();
    page = Math.min(page, Math.max(0, Math.ceil(events.length / pageSize) - 1));
    const visible = events.slice(page * pageSize, (page + 1) * pageSize);
    const ribbon = ruler("Execution sequence", "Position by boundary · time unavailable");
    const timeline = node("div", null, "sequence");
    for (const event of visible) {
        const marker = button(seq(event.seq), () => choose(event, true), event.status === "error" ? "fault" : "");
        marker.title = event.name;
        marker.setAttribute("aria-pressed", event.seq === state.selected);
        marker.setAttribute("aria-label", `Sequence ${event.seq}, ${event.name}`);
        timeline.append(marker);
    }
    ribbon.append(timeline);
    put("timeline", ribbon);
    if (!visible.length) {
        put("events", empty(trace.events.length ? "No boundaries match your filters." : "This recording has no boundaries."));
        return;
    }
    const table = node("table");
    table.setAttribute("aria-label", "Execution boundaries");
    const head = table.createTHead().insertRow();
    for (const title of ["Seq", "Boundary", "Outcome", "Duration"]) {
        const th = node("th", title);
        th.scope = "col";
        head.append(th);
    }
    const body = table.createTBody();
    for (const event of visible) {
        const row = body.insertRow();
        row.classList.toggle("selected", event.seq === state.selected);
        row.insertCell().textContent = seq(event.seq);
        const select = button(event.name, () => choose(event, true));
        select.setAttribute("aria-pressed", event.seq === state.selected);
        row.insertCell().append(select);
        row.insertCell().append(node("span", event.status === "error" ? "Error" : "Recorded", event.status === "error" ? "fault" : "good"));
        row.insertCell().textContent = "Unavailable";
    }
    const scroll = node("div", null, "table-scroll");
    scroll.append(table);
    if (events.length > pageSize) {
        const controls = node("div", null, "result-foot");
        const back = button("Previous", () => { page--; renderTrace(); });
        const next = button("Next", () => { page++; renderTrace(); });
        back.disabled = page === 0;
        next.disabled = (page + 1) * pageSize >= events.length;
        controls.append(back, node("span", `${page * pageSize + 1}–${page * pageSize + visible.length} of ${events.length}`), next);
        scroll.append(controls);
    }
    put("events", scroll);
}

function renderDetails() {
    if (state.view === "bench") {
        put("details", node("p", "Benchmark runs have no selected boundary. Runtime and hardware metadata appear alongside each run.", "meta"));
        return;
    }
    const event = state.faultTrack ?? state.trace?.events[state.selected];
    if (!event) {
        put("details", node("p", "Select an interaction to inspect its evidence.", "meta"));
        return;
    }
    const cls = event.status === "error" ? "fault" : "good";
    const breakdown = node("details");
    breakdown.append(node("summary", "Interaction structure"));
    breakdown.append(info([["Input", event.input], ["Result", event.result], ["Values", "Hidden by design"]]));
    const facts = [["Sequence", seq(event.seq)], ["Duration", "Unavailable"],
        ["Integrity", state.faultTrack ? "Scenario data" : state.trace.integrity]];
    if (state.faultTrack) facts[2][1] = event.source;
    if (event.fault) facts.push(["Injected fault", event.fault]);
    const sections = [node("div", state.faultTrack ? "Track evidence" : "Selected interaction", "eyeline"),
        node("h2", event.name), node("span", event.status === "error" ? "Error" : "Success", "status-label " + cls),
        info(facts), breakdown];
    if (state.trace?.synthetic && !state.faultTrack && demo.summary.remaining_mutations.includes(event.seq)) {
        const context = node("section", null, "inspector-evidence");
        context.append(node("div", "Related regression", "eyeline"), node("h3", "Retained fault site"),
            node("p", "This boundary's timeout remains in the minimized fixture."),
            button("Compare executions", () => view("compare")));
        sections.push(context);
    }
    put("details", ...sections);
}

function selectArtifact(artifacts, selected, placeholder, action) {
    const select = node("select");
    select.setAttribute("aria-label", placeholder);
    const first = node("option", placeholder);
    first.value = "";
    select.append(first);
    for (const [index, artifact] of artifacts.entries()) {
        const option = node("option", artifact.name);
        option.value = String(index);
        option.selected = artifact === selected;
        select.append(option);
    }
    select.addEventListener("change", () => action(select.value === "" ? null : artifacts[Number(select.value)]));
    return select;
}

function scenarioEvents(caseData) {
    return caseData.calls.map((call, index) => {
        const status = Object.hasOwn(call, "error") ? "error" : "ok";
        const mutation = caseData.name.split("+").find(part => part.startsWith(index + "-"));
        return {...summaryEvent({...call, seq: index, status}), fault: mutation?.slice(String(index).length + 1)};
    });
}

function renderTracks() {
    const traces = state.artifacts.filter(item => item.kind === "trace");
    const demoTrace = state.demo ? traces.find(item => item.synthetic) : null;
    const demoFault = state.demo && !state.tracks[1];
    const start = state.trackStart ?? 0;
    const rowLabels = ["Original recording", "Fault-injected execution", "Corrected execution"];
    const lanes = state.tracks.map(track => track?.events ?? null);
    lanes[0] ??= demoTrace?.events ?? null;
    if (demoFault) lanes[1] = scenarioEvents(demo.experiment);
    const length = Math.max(...lanes.map(events => events?.length ?? 0));
    const ribbon = ruler("Synchronized tracks", length ? `Sequences ${seq(start)}–${seq(Math.min(length - 1, start + 23))}` : "Sequence only");
    const list = node("div", null, "track-grid");
    for (let index = 0; index < 3; index++) {
        const track = node("div", null, "track");
        const trackHeading = node("span");
        const picker = selectArtifact(traces, state.tracks[index], "Choose recording", selected => {
            state.tracks[index] = selected;
            state.trackStart = 0;
            state.faultTrack = null;
            render();
            $("tracks").querySelectorAll("select")[index]?.focus();
        });
        picker.setAttribute("aria-label", rowLabels[index]);
        trackHeading.append(node("strong", rowLabels[index]), picker);
        track.append(trackHeading);
        const events = lanes[index];
        if (!events) {
            track.append(node("p", state.demo && index === 2 ? "Corrected replay passed · event recording unavailable." : "No recording selected.", "empty"));
        } else {
            const sequence = node("div", null, "sequence");
            if (demoFault && index === 1) trackHeading.append(node("small", "Fixture outcomes · replay evidence below"));
            for (let seqIndex = start; seqIndex < Math.min(start + 24, length); seqIndex++) {
                const event = events[seqIndex];
                const marker = button(seq(seqIndex), () => {
                    state.trackSelected = seqIndex;
                    state.faultTrack = {...event, source: demoFault && index === 1
                        ? "Scenario fixture" : state.tracks[index]?.integrity ?? "Engine-validated demo"};
                    render();
                    $("tracks").querySelectorAll(".track")[index].querySelector('[aria-pressed="true"]')?.focus();
                }, event?.status === "error" || event?.fault ? "fault" : "");
                marker.disabled = !event;
                marker.title = event ? `${event.name} · ${event.fault ?? event.status}` : "Boundary unavailable";
                marker.setAttribute("aria-pressed", Boolean(event && seqIndex === state.trackSelected));
                marker.append(node("span", event ? (event.fault ?? event.name) : "Unavailable"));
                sequence.append(marker);
            }
            track.append(sequence);
        }
        list.append(track);
    }
    const scroller = node("div", null, "track-scroll");
    list.style.minWidth = Math.min(24, Math.max(0, length - start)) * 64 + 150 + "px";
    scroller.append(list);
    ribbon.append(scroller);
    if (length > 24) {
        const paging = node("div", null, "ruler-head");
        const prev = button("Previous segment", () => { state.trackStart = Math.max(0, start - 24); renderTracks(); });
        const next = button("Next segment", () => { state.trackStart = start + 24; renderTracks(); });
        prev.disabled = start === 0;
        next.disabled = start + 24 >= length;
        paging.append(prev, next);
        ribbon.append(paging);
    }
    put("tracks", ribbon, node("p", "Sequence alignment alone establishes neither call identity nor timing.", "track-note"));
}

function resultColumn(title, report) {
    const col = node("div");
    col.append(node("h3", title));
    if (!report) {
        col.append(node("p", "No result selected.", "meta"));
        return col;
    }
    col.append(node("span", report.passed ? "Pass" : "Fail", "status-label " + (report.passed ? "good" : "fault")),
        info([["Classification", report.reason], ["Consumed / expected", `${count(report.consumed)} / ${report.expected_calls}`],
            ["Observed output", report.passed ? "Expectation matched" : "Unavailable in report"]]));
    return col;
}

function exportDemo() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(demo.fixture, null, 2) + "\n"], {type: "application/json"}));
    const download = node("a");
    download.href = url;
    download.download = "regression.json";
    download.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    message("Synthetic regression fixture exported");
}

function renderDemoResults(body) {
    const charges = demo.summary.remaining_mutations.map(i => demo.experiment.calls[i].name);
    const finding = node("div", null, "finding");
    finding.append(node("div", `Failure classification / ${demo.summary.finding}`, "eyeline"),
        node("h2", "Unsafe payment retry"),
        node("p", `The agent attempted the protected ${charges.join(", ")} boundary again after a simulated timeout. Replay rejected the attempt.`));
    const mutations = node("div", null, "mutations");
    const list = demo.summary.discovered_case.split("+");
    for (const item of list) {
        const [position, ...kind] = item.split("-");
        const retained = demo.summary.remaining_mutations.includes(Number(position));
        mutations.append(node("span", `${seq(position)} · ${kind.join("-")}${retained ? " · retained" : " · removed"}`, retained ? "" : "removed"));
    }
    const comparison = node("div", null, "dual");
    comparison.append(resultColumn("Defective agent", demo.defective), resultColumn("Corrected agent", demo.corrected));
    const actions = node("div", null, "result-foot");
    actions.append(node("span", `Expected: ${JSON.stringify(demo.fixture.scenarios[0].expect.output)} · Synthetic fixture`, "meta"));
    const cases = node("details");
    cases.append(node("summary", `Experiment results · ${demo.summary.experiments} generated + control`));
    const table = node("table");
    for (const caseData of demo.results) {
        const row = table.insertRow();
        row.insertCell().textContent = caseData.name;
        row.insertCell().textContent = caseData.reason;
    }
    cases.append(table);
    body.append(finding, node("div", `Mutation reduction · ${list.length} → ${demo.summary.remaining_mutations.length}`, "eyeline"),
        mutations, comparison, actions, cases);
}

function renderImportedResults(body) {
    const reports = state.artifacts.filter(item => item.kind === "report" && !item.synthetic);
    const evidence = state.activeEvidence;
    if (evidence?.kind === "fixture") {
        const record = evidence.synthetic ? demo.fixture.scenarios.map(item => ({
            name: item.name, calls: item.calls.length, outputShape: shape(item.expect.output)
        })) : evidence.cases;
        body.append(node("h2", evidence.name),
            info(record.slice(0, 30).map(item => [item.name, `${item.calls} calls · expected ${item.outputShape}`])));
    }
    if (evidence?.kind === "report" && evidence.synthetic) {
        body.append(resultColumn(evidence.name, evidence.results[0]));
    }
    if (evidence?.synthetic) return;
    if (!reports.length) {
        if (!evidence) body.append(node("p", "Import replay reports or a fixture to inspect regression evidence.", "meta"));
        return;
    }
    const left = state.reports[0] ?? (evidence?.kind === "report" && !evidence.synthetic ? evidence : reports[0]);
    const right = state.reports[1];
    const fields = node("div", null, "report-controls");
    fields.append(selectArtifact(reports, left, "Baseline report", item => { state.reports[0] = item; renderResults(); }),
        selectArtifact(reports, right, "Comparison report", item => { state.reports[1] = item; renderResults(); }));
    const caseSelect = node("select");
    caseSelect.setAttribute("aria-label", "Regression case");
    const cases = [...new Map([...left.results, ...(right?.results ?? [])].map(item => [item.caseId, item.name]))];
    for (const [index, [caseId, name]] of cases.entries()) {
        const option = node("option", name);
        option.value = String(index);
        option.selected = caseId === state.caseName;
        caseSelect.append(option);
    }
    const selected = cases[Number(caseSelect.value)]?.[0];
    caseSelect.addEventListener("change", () => { state.caseName = cases[Number(caseSelect.value)][0]; renderResults(); });
    fields.append(caseSelect);
    const layout = node("div", null, "dual");
    layout.append(resultColumn("Baseline", left.results.find(item => item.caseId === selected)),
        resultColumn("Comparison", right?.results.find(item => item.caseId === selected)));
    body.append(fields, layout);
}

function renderResults() {
    $("results").hidden = state.view === "bench";
    if ($("results").hidden) return;
    const strip = node("div", null, "strip");
    const synthetic = state.demo && !state.activeEvidence &&
        (state.demoFinding || !state.artifacts.some(item => item.kind === "report" && !item.synthetic));
    strip.append(node("span", synthetic ? "Failure microscope" : "Regression evidence"),
        node("span", synthetic || state.activeEvidence?.synthetic ? "Synthetic demo" : "Imported evidence", "meta"));
    if (synthetic || (state.activeEvidence?.synthetic && state.activeEvidence.kind === "fixture")) {
        strip.append(button("Export regression fixture", exportDemo, "primary"));
    }
    const body = node("div", null, "result-body");
    if (synthetic) renderDemoResults(body);
    else {
        if (state.demo) strip.append(button("Show demo finding", () => {
            state.activeEvidence = null;
            state.demoFinding = true;
            renderResults();
        }));
        renderImportedResults(body);
    }
    put("results", strip, body);
}

function renderBench() {
    const runs = state.artifacts.filter(item => item.kind === "benchmark");
    if (!runs.length) {
        put("benchmarks", empty("Import benchmark JSON produced by agentblackbox benchmark."));
        return;
    }
    const maximum = Math.max(1, ...runs.flatMap(run => ["direct", "record", "replay"].map(key => run.timings[key])));
    const content = [empty("Median wall time per call · shared linear scale in nanoseconds. Environments and configurations may differ.")];
    for (const run of runs) {
        const panel = node("section", null, "benchmark");
        const body = node("div", null, "bench-body");
        const bars = node("div", null, "bars");
        for (const [metric, description] of [["direct", "Direct"], ["record", "Recording"], ["replay", "Replay"]]) {
            const row = node("div", null, "bar");
            const bar = node("meter");
            bar.min = 0;
            bar.max = maximum;
            bar.value = run.timings[metric];
            bar.setAttribute("aria-label", description + " latency");
            row.append(node("span", description), bar,
                node("span", run.timings[metric].toLocaleString(undefined, {maximumFractionDigits: 2}) + " ns"));
            bars.append(row);
        }
        body.append(bars, info(run.metrics));
        panel.append(node("h2", run.name), body);
        content.push(panel);
    }
    put("benchmarks", ...content);
}

function render() {
    renderNavigator();
    if (state.view === "trace") renderTrace();
    if (state.view === "compare") renderTracks();
    if (state.view === "bench") renderBench();
    renderDetails();
    renderResults();
}

async function importFiles(files) {
    let last = null;
    let rejected = 0;
    let errorMessage = "";
    for (const file of files.slice(0, 16)) {
        try {
            requireData(state.artifacts.length < 16, "Workspace is limited to 16 artifacts.");
            requireData(file.size <= limitBytes, "File exceeds the 16 MiB Studio limit.");
            const text = new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
            const data = file.name.toLowerCase().endsWith(".jsonl") ? parseTrace(text) : parseJSON(text);
            last = {...data, name: label(file.name)};
            state.artifacts.push(last);
        } catch (error) {
            rejected++;
            errorMessage = error instanceof SyntaxError || error instanceof TypeError
                ? "Malformed JSON or UTF-8 artifact." : error.message;
        }
    }
    if (files.length > 16) {
        rejected += files.length - 16;
        errorMessage = "A selection is limited to 16 files.";
    }
    if (last) activate(last);
    message(rejected ? `${rejected} rejected · ${errorMessage}` : "Local artifacts loaded · payloads hidden");
}

document.querySelectorAll("[data-view]").forEach(item => item.addEventListener("click", () => view(item.dataset.view)));
$("import").addEventListener("click", () => $("files").click());
$("files").addEventListener("change", event => {
    const selected = Array.from(event.target.files);
    event.target.value = "";
    if (selected.length) {
        $("import").disabled = true;
        $("clear").disabled = true;
        importFiles(selected).finally(() => {
            $("import").disabled = false;
            renderNavigator();
        });
    }
});
$("demo").addEventListener("click", addDemo);
$("clear").addEventListener("click", () => {
    Object.assign(state, {artifacts: [], trace: null, selected: null, demo: false, activeEvidence: null, faultTrack: null,
        tracks: [null, null, null], reports: [null, null], trackStart: 0});
    view("trace");
    message("Workspace cleared");
});
$("theme").addEventListener("click", () => {
    const theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = theme;
    $("theme").setAttribute("aria-pressed", theme === "dark");
});
for (const input of [$("search"), $("status")]) input.addEventListener("input", () => { page = 0; renderTrace(); });

document.addEventListener("keydown", event => {
    if (state.view !== "trace" || event.altKey || event.ctrlKey || event.metaKey ||
        ["INPUT", "SELECT", "TEXTAREA"].includes(event.target.tagName)) return;
    if (event.key === "/") {
        event.preventDefault();
        $("search").focus();
    }
    if (!["ArrowUp", "ArrowDown"].includes(event.key) || !event.target.closest("#events, #timeline")) return;
    const candidates = filtered();
    const index = candidates.findIndex(item => item.seq === state.selected);
    const next = candidates[Math.max(0, Math.min(candidates.length - 1, index + (event.key === "ArrowDown" ? 1 : -1)))];
    if (next) {
        event.preventDefault();
        choose(next, true);
    }
});

for (const [side, direction, minimum, maximum] of [["nav", 1, 150, 420], ["inspector", -1, 180, 480]]) {
    const workbench = document.querySelector(".workbench");
    const separator = $("split-" + side);
    const collapse = $("collapse-" + side);
    const panel = side === "nav" ? document.querySelector(".navigator") : document.querySelector(".inspector");
    const closed = side + "-closed";
    const resize = delta => {
        const width = Math.min(maximum, Math.max(minimum, panel.getBoundingClientRect().width + delta * direction));
        workbench.style.setProperty("--" + side, width + "px");
    };
    collapse.addEventListener("click", () => {
        const isOpen = !workbench.classList.toggle(closed);
        collapse.setAttribute("aria-expanded", isOpen);
        separator.tabIndex = isOpen ? 0 : -1;
    });
    separator.addEventListener("keydown", event => {
        if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
        event.preventDefault();
        resize(event.key === "ArrowLeft" ? -16 : 16);
    });
    separator.addEventListener("pointerdown", event => {
        if (!workbench.classList.contains(closed)) separator.setPointerCapture(event.pointerId);
    });
    separator.addEventListener("pointermove", event => {
        if (separator.hasPointerCapture(event.pointerId)) resize(event.movementX);
    });
}

if (demo) addDemo();
else render();
