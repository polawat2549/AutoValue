// Keep each tab's search separate. Only navigate back to this site's search.
(() => {
  try {
    const key = "autovalue.lastSearch";
    if (document.querySelector("#search-form")) {
      document.addEventListener("click", (event) => {
        const link = event.target.closest("a");
        if (
          !link ||
          link.origin !== location.origin ||
          !/^\/cars\/\d+$/.test(link.pathname)
        )
          return;
        sessionStorage.setItem(
          key,
          JSON.stringify({ car: link.pathname, query: location.search }),
        );
      });
    }
    const back = document.querySelector("#back-to-search");
    if (!back) return;
    const saved = JSON.parse(sessionStorage.getItem(key));
    if (saved?.car !== location.pathname) return;
    const url = new URL("/", location.origin);
    url.search = saved.query;
    url.hash = "listing-" + location.pathname.split("/").pop();
    back.href = url.href;
    back.textContent = "← กลับไปผลค้นหาเดิม";
  } catch {
    // The normal search link still works if storage is unavailable.
  }
})();
