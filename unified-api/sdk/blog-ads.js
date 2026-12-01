/* Blog Platform V2 public SDK. No React dependency; never injects host-page HTML. */
(function () {
  "use strict";
  function safeJson(value) {
    return JSON.stringify(value).replace(/</g, "\\u003c").replace(/>/g, "\\u003e").replace(/&/g, "\\u0026");
  }
  function mount(options) {
    if (!options || !options.apiBase || !options.placementId || !options.element) throw new Error("apiBase, placementId and element are required");
    var target = typeof options.element === "string" ? document.querySelector(options.element) : options.element;
    if (!target) return Promise.resolve(false);
    var endpoint = options.apiBase.replace(/\/$/, "");
    var query = new URLSearchParams();
    if (options.category) query.set("category", options.category);
    if (options.tag) query.set("tag", options.tag);
    return fetch(endpoint + "/api/v2/sdk/ad/" + encodeURIComponent(options.placementId) + "?" + query.toString(), {
      method: "GET", mode: "cors", credentials: "omit", headers: { "Accept": "application/json" }
    }).then(function (r) { if (!r.ok) throw new Error("Ad request rejected: " + r.status); return r.json(); })
      .then(function (payload) {
        if (!payload.ad) return false;
        var ad = payload.ad, frame = document.createElement("iframe");
        frame.title = "Advertisement";
        frame.width = String(ad.width); frame.height = String(ad.height);
        frame.setAttribute("sandbox", "allow-scripts allow-popups");
        frame.setAttribute("referrerpolicy", "no-referrer");
        frame.style.cssText = "border:0;max-width:100%;overflow:hidden";
        var doc = '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><style>body{margin:0;font:14px Arial,sans-serif}a{display:block;color:inherit;text-decoration:none}img{max-width:100%;height:auto;display:block}.label{font-size:10px;color:#666;padding:3px 5px}</style><div class="label">Advertisement</div><a id="ad" target="_blank" rel="noopener noreferrer"><div id="title"></div><div id="body"></div><img id="image"></a><script>document.getElementById("ad").href=' + safeJson(ad.destination_url) + ';document.getElementById("title").textContent=' + safeJson(ad.title) + ';document.getElementById("body").textContent=' + safeJson(ad.body) + ';var im=document.getElementById("image");var src=' + safeJson(ad.image_url || "") + ';if(src)im.src=src;else im.remove();document.getElementById("ad").addEventListener("click",function(){parent.postMessage({type:"blogads-click",eventId:' + safeJson(ad.click_event_id) + '},"*")});<\\/script>';
        frame.srcdoc = doc;
        target.replaceChildren(frame);
        var reported = false;
        if ("IntersectionObserver" in window) {
          var observer = new IntersectionObserver(function (entries) {
            entries.forEach(function (entry) {
              if (!reported && entry.isIntersecting && entry.intersectionRatio >= 0.5) {
                reported = true; observer.disconnect();
                fetch(endpoint + "/api/v2/sdk/events", {method:"POST",mode:"cors",credentials:"omit",headers:{"Content-Type":"application/json"},body:JSON.stringify({event_id:ad.impression_event_id,event_type:"impression"})}).catch(function(){});
              }
            });
          }, {threshold:[0.5]});
          observer.observe(frame);
        }
        function onClickMessage(event) {
          if (event.source !== frame.contentWindow || !event.data || event.data.type !== "blogads-click" || event.data.eventId !== ad.click_event_id) return;
          window.removeEventListener("message", onClickMessage);
          fetch(endpoint + "/api/v2/sdk/events", {method:"POST",mode:"cors",credentials:"omit",headers:{"Content-Type":"application/json"},body:JSON.stringify({event_id:ad.click_event_id,event_type:"click"})}).catch(function(){});
        }
        window.addEventListener("message", onClickMessage);
        return true;
      }).catch(function (err) { if (options.onError) options.onError(err); return false; });
  }
  window.BlogAds = { mount: mount };
})();