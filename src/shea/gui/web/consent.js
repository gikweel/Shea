/* Shea first-run consent gate.
 * Loaded on every GUI page before app logic: if the current legal text
 * has not been accepted on this install, a blocking overlay asks for
 * explicit acknowledgement before the app can be used.
 */
(function () {
  "use strict";

  function buildOverlay() {
    const backdrop = document.createElement("div");
    backdrop.className = "shea-consent-backdrop";
    backdrop.setAttribute("role", "dialog");
    backdrop.setAttribute("aria-modal", "true");
    backdrop.setAttribute("aria-label", "Terms and privacy acknowledgement");
    backdrop.innerHTML = [
      '<div class="shea-consent-panel">',
      "  <h1>Welcome to Shea</h1>",
      '  <p>Before you start, please review how this app works and agree to its terms. This is a local, user-sovereign agent: models propose actions, the core authorizes them, and your data stays on this machine unless you connect it to something else.</p>',
      "  <h2>What this means for you</h2>",
      "  <ul>",
      "    <li><strong>Local first.</strong> Your chats, tasks, and workspace live on this computer.</li>",
      "    <li><strong>Model calls.</strong> Prompts are sent to the AI provider you configure; see the privacy policy for what leaves your machine.</li>",
      "    <li><strong>Agent actions.</strong> The agent can read/write files and run tools only inside the boundaries you allow, and every action is auditable.</li>",
      "    <li><strong>No warranty.</strong> The software is provided as is; you are responsible for how you use it.</li>",
      "  </ul>",
      '  <div class="shea-consent-links">',
      '    <a href="/terms.html">Terms &amp; Conditions</a>',
      '    <a href="/privacy.html">Privacy Policy</a>',
      "  </div>",
      '  <label class="shea-consent-agree">',
      '    <input type="checkbox" id="shea-consent-check" />',
      "    <span>I have read and agree to the Terms &amp; Conditions and the Privacy Policy.</span>",
      "  </label>",
      '  <div class="shea-consent-error" id="shea-consent-error"></div>',
      '  <div class="shea-consent-actions">',
      '    <button type="button" class="shea-consent-button" id="shea-consent-accept" disabled>Agree &amp; Continue</button>',
      "  </div>",
      "</div>",
    ].join("\n");
    return backdrop;
  }

  function showGate() {
    const backdrop = buildOverlay();
    document.body.appendChild(backdrop);
    const checkbox = backdrop.querySelector("#shea-consent-check");
    const button = backdrop.querySelector("#shea-consent-accept");
    const error = backdrop.querySelector("#shea-consent-error");

    checkbox.addEventListener("change", () => {
      button.disabled = !checkbox.checked;
      error.textContent = "";
    });

    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        const response = await fetch("/api/consent/accept", { method: "POST" });
        if (!response.ok) throw new Error("status " + response.status);
        backdrop.remove();
        document.dispatchEvent(new CustomEvent("shea:consent-accepted"));
      } catch (err) {
        error.textContent = "Could not save your acceptance. Check that the local server is running, then try again.";
        button.disabled = false;
      }
    });
  }

  async function init() {
    try {
      const response = await fetch("/api/consent/status");
      if (!response.ok) return;
      const status = await response.json();
      if (!status.accepted) showGate();
    } catch (err) {
      /* server unreachable: page is broken anyway, don't block on consent */
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
