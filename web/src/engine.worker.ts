/** Runs the Python engine off the main thread, so the page stays responsive. */
import type { PyodideAPI } from "pyodide";
import type { FromWorker, ToWorker } from "./engine";

let call: ((action: string, body: string, points: number) => { toJs(): [number, string]; destroy(): void }) | null = null;

const send = (m: FromWorker) => postMessage(m);

async function boot({ runtime, packages, wheels }: Extract<ToWorker, { type: "boot" }>) {
  const { loadPyodide } = (await import(/* @vite-ignore */ `${runtime}pyodide.mjs`)) as typeof import("pyodide");
  const py: PyodideAPI = await loadPyodide({
    indexURL: runtime,
    packages,
    // One visitor on their own machine: no server to protect, and WebAssembly is
    // slower than native, so allow more time than the hosted API does.
    env: {
      HOME: "/home/pyodide",
      OPENLINE_CPU_BUDGET_S: "180",
      OPENLINE_COMPARE_CPU_BUDGET_S: "420",
      OPENLINE_WALL_BUDGET_S: "420",
    },
  });
  await py.loadPackage(wheels);
  call = py.pyimport("openline.browser").call;
}

// A failed download of the WebAssembly file leaves loadPyodide() pending for ever and
// surfaces only here
addEventListener("unhandledrejection", (e) => {
  if (!call) send({ type: "failed", message: String(e.reason) });
});

onmessage = async (e: MessageEvent<ToWorker>) => {
  const m = e.data;
  if (m.type === "boot") {
    try {
      await boot(m);
      send({ type: "ready" });
    } catch (err) {
      send({ type: "failed", message: String(err) });
    }
    return;
  }
  try {
    const out = call!(m.action, m.body, m.points);
    const [status, text] = out.toJs();
    out.destroy();
    send({ type: "done", id: m.id, status, text });
  } catch (err) {
    send({ type: "crashed", id: m.id, message: String(err) });
  }
};
