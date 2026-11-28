import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

function loadOptions(path, globals) {
  const source = readFileSync(new URL(path, import.meta.url), "utf8");
  const script = path.endsWith(".vue") ? source.split("<script>")[1].split("</script>")[0] : source;
  return runInNewContext(script.replace(/^import .*;$/gm, "").replace("export default", "globalThis.options ="), globals);
}

test("device selection reaches the log API and persists for pagination and live queries", () => {
  const requests = [];
  const chain = {
    url(value) { this.request = new URL(value); return this; },
    method() { return this; },
    success() { return this; },
    fail() { return this; },
    networkFail() { return this; },
    send() { requests.push(this.request); },
  };
  const admin = loadOptions("../src/apis/module/admin.js", {
    URLSearchParams,
    getServiceUrl: () => "http://localhost",
    RequestService: { sendRequest: () => chain },
  });
  const view = loadOptions("../src/views/ServerLog.vue", {
    Api: { admin }, HeaderBar: {}, VersionFooter: {}, CustomButton: {},
  });
  const page = { ...view.data(), ...view.methods };
  page.deviceId = "aa:bb:cc:dd:ee:01";
  page.keyword = "ASR";
  page.handleSearch();
  page.goToPage(2);
  page.realtime = true;
  page.buffer = ["2026-11-27 15:00:01 - INFO - ASR"];
  page.pollLive(false);
  page.realtime = false;
  page.deviceId = "";
  page.handleSearch();

  assert.equal(requests.length, 4);
  assert.equal(requests[0].pathname, "/admin/server-log");
  for (const request of requests.slice(0, 3)) {
    assert.equal(request.searchParams.get("deviceId"), "aa:bb:cc:dd:ee:01");
  }
  assert.equal(requests[0].searchParams.get("keyword"), "ASR");
  assert.equal(requests[1].searchParams.get("page"), "2");
  assert.equal(requests[2].searchParams.get("after"), "2026-11-27 15:00:01");
  assert.equal(requests[3].searchParams.has("deviceId"), false);
});
