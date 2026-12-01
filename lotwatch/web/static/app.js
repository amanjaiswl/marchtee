// Run button: start the pipeline and stream its log over SSE.
function startRun() {
  const btn = document.getElementById("run-btn");
  const log = document.getElementById("run-log");
  if (!btn || !log) return;
  btn.disabled = true;
  btn.textContent = "Running…";
  log.textContent = "";
  fetch("/run", { method: "POST" }).then(() => {
    const es = new EventSource("/run/stream");
    es.addEventListener("line", (e) => {
      // collapse repeated progress lines (extract: n/N) into one
      const lines = log.textContent.split("\n");
      const prefix = e.data.split(":")[0];
      if (lines.length > 1 && lines[lines.length - 2].startsWith(prefix + ":") && /\d+\/\d+/.test(e.data)) {
        lines[lines.length - 2] = e.data;
        log.textContent = lines.join("\n");
      } else {
        log.textContent += e.data + "\n";
      }
      log.scrollTop = log.scrollHeight;
    });
    es.addEventListener("done", () => {
      es.close();
      btn.textContent = "Done, refreshing…";
      setTimeout(() => location.reload(), 1200);
    });
    es.onerror = () => { es.close(); btn.disabled = false; btn.textContent = "Run now"; };
  });
}

function injectMessages() {
  const btn = document.getElementById("inject-btn");
  btn.disabled = true;
  fetch("/demo/inject", { method: "POST" }).then(r => r.json()).then(d => {
    btn.textContent = `${d.injected} new messages arrived`;
    const log = document.getElementById("run-log");
    if (log) log.textContent += `inbox: ${d.injected} new customer messages received\n`;
  });
}

function cssVar(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}
