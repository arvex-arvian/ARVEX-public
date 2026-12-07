// Minimal service worker: a home-screen web app needs one to receive Web Push. It caches nothing.
self.addEventListener("push", (event) => {
  event.waitUntil(self.registration.showNotification("ARVEX spike", { body: "Push arrived" }));
});
