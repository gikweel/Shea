/* Shea login gate for hosted deployments.
 * Loaded on every GUI page before the consent gate. When the server has
 * SHEA_API_TOKEN set (hosted mode) and this browser is not authenticated,
 * a blocking overlay asks for the access token and exchanges it for an
 * HTTP-only cookie, then reloads so the app (and consent gate) initialise
 * normally. On a desktop/local install without SHEA_API_TOKEN this file is
 * a no-op.
 */
(function () {
  "use strict";

  function buildOverlay() {
    const backdrop = document.createElement("div");
    backdrop.className = "shea-consent-backdrop";
    backdrop.setAttribute("role", "dialog");
    backdrop.setAttribute("aria-modal", "true");
    backdrop.setAttribute("aria-label", "Access token required");
    backdrop.innerHTML = [
      '<div class="shea-consent-panel">',
      "  <h1>Shea is locked</h1>",
      "  <p>This Shea instance is hosted with access protection. Enter the access token to continue.</p>",
      '  <label class="shea-consent-agree">',
      '    <input type="password" id="shea-auth-token" autocomplete="current-password" placeholder="Access token" style="width:100%" />',
      "  </label>",
      '  <div class="shea-consent-error" id="shea-auth-error"></div>',
      '  <div class="shea-consent-actions">',
      '    <button type="button" class="shea-consent-button" id="shea-auth-login">Unlock</button>',
      "  </div>",
      "</div>",
    ].join("\n");
    return backdrop;
  }

  function showLogin() {
    const backdrop = buildOverlay();
    document.body.appendChild(backdrop);
    const input = backdrop.querySelector("#shea-auth-token");
    const button = backdrop.querySelector("#shea-auth-login");
    const error = backdrop.querySelector("#shea-auth-error");

    async function attempt() {
      button.disabled = true;
      error.textContent = "";
      try {
        const response = await fetch("/api/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ token: input.value }),
        });
        if (!response.ok) throw new Error("status " + response.status);
        // Reload so every gate (consent, app init) runs as an
        // authenticated session.
        window.location.reload();
      } catch (err) {
        error.textContent = "That token was not accepted. Try again.";
        button.disabled = false;
      }
    }

    button.addEventListener("click", attempt);
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") attempt();
    });
    input.focus();
  }

  document.addEventListener("DOMContentLoaded", async () => {
    let status;
    try {
      const response = await fetch("/api/auth/status");
      status = await response.json();
    } catch (err) {
      return; // Server unreachable; let the rest of the app handle it.
    }
    if (status.required && !status.authenticated) showLogin();
  });
})();
