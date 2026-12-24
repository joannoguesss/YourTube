const form = document.querySelector("#login-form");
const password = document.querySelector("#password");
const errorText = document.querySelector("#login-error");

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  errorText.hidden = true;
  let message = "Could not reach YourTube. Check that it is still running.";
  try {
    const response = await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: password.value }),
    });
    if (response.ok) {
      location.replace("/");
      return;
    }
    message = (await response.json()).error ?? message;
  } catch {
    // Keep the connection message.
  }
  errorText.textContent = message;
  errorText.hidden = false;
  password.select();
});
