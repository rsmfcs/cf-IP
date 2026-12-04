/**
 * Independent Cloudflare watchdog for rsmfcs/cf-IP.
 *
 * Required Worker secret:
 *   GH_TOKEN - GitHub fine-grained token with Actions: Read and write
 *
 * Cron: 57 * * * * UTC
 * The Worker checks the actual GitHub Actions workflow history. It dispatches
 * the scan workflow only when no run is active and no successful scan finished
 * within the last four hours.
 */
const OWNER = "rsmfcs";
const REPO = "cf-IP";
const WORKFLOW = "update.yml";
const BRANCH = "main";
const API = "https://api.github.com";

const SUCCESS_FRESH_MS = 4 * 60 * 60 * 1000;
const FAILURE_COOLDOWN_MS = 60 * 60 * 1000;
const ACTIVE_STATUSES = new Set(["queued", "in_progress", "waiting", "requested"]);

async function github(path, env, options = {}) {
  return fetch(API + path, {
    ...options,
    headers: {
      Authorization: "Bearer " + env.GH_TOKEN,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "cf-ip-external-watchdog",
      ...(options.headers || {}),
    },
  });
}

function runTimestamp(run) {
  const value = Date.parse(run.updated_at || run.created_at || "");
  return Number.isFinite(value) ? value : 0;
}

async function checkAndDispatch(env) {
  if (!env.GH_TOKEN) throw new Error("Missing Worker secret: GH_TOKEN");

  const response = await github(
    "/repos/" + OWNER + "/" + REPO + "/actions/workflows/" + WORKFLOW + "/runs?per_page=50",
    env
  );

  // Fail closed: never trigger a scan blindly if GitHub history cannot be read.
  if (!response.ok) {
    const detail = await response.text();
    throw new Error("Could not read GitHub Actions runs: HTTP " + response.status + ": " + detail);
  }

  const payload = await response.json();
  const runs = Array.isArray(payload.workflow_runs) ? payload.workflow_runs : [];
  const now = Date.now();

  const active = runs.find((run) => ACTIVE_STATUSES.has(run.status));
  if (active) {
    console.log("Skipped: CF-IP workflow is already " + active.status + " (run #" + active.run_number + ").");
    return;
  }

  const latestSuccess = runs
    .filter((run) => run.conclusion === "success")
    .sort((a, b) => runTimestamp(b) - runTimestamp(a))[0];

  if (latestSuccess && runTimestamp(latestSuccess) >= now - SUCCESS_FRESH_MS) {
    console.log("Skipped: successful CF-IP scan #" + latestSuccess.run_number + " completed within the last four hours.");
    return;
  }

  const recentFailure = runs
    .filter((run) =>
      run.status === "completed" &&
      run.conclusion &&
      run.conclusion !== "success" &&
      runTimestamp(run) >= now - FAILURE_COOLDOWN_MS
    )
    .sort((a, b) => runTimestamp(b) - runTimestamp(a))[0];

  if (recentFailure) {
    console.log("Skipped: CF-IP run #" + recentFailure.run_number + " failed within the last hour; next hourly check will reconsider.");
    return;
  }

  const dispatch = await github(
    "/repos/" + OWNER + "/" + REPO + "/actions/workflows/" + WORKFLOW + "/dispatches",
    env,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ref: BRANCH, inputs: { source: "watchdog" } }),
    }
  );

  if (dispatch.status !== 204) {
    const detail = await dispatch.text();
    throw new Error("CF-IP workflow dispatch failed: HTTP " + dispatch.status + ": " + detail);
  }

  console.log("Dispatched overdue CF-IP scan through workflow_dispatch.");
}

export default {
  async scheduled(_event, env, ctx) {
    ctx.waitUntil(checkAndDispatch(env));
  },

  async fetch(request, env) {
    if (request.method !== "GET") {
      return new Response("Method Not Allowed", { status: 405 });
    }

    return Response.json({
      service: "cf-ip-external-watchdog",
      repository: OWNER + "/" + REPO,
      workflow: WORKFLOW,
      cron: "57 * * * * UTC",
      check_interval: "hourly",
      success_freshness_minutes: 240,
      failure_retry_cooldown_minutes: 60,
      token_configured: Boolean(env.GH_TOKEN),
    });
  },
};
