# Blog Platform V2 Advertising SDK

Include `blog-ads.js` on a page without React. Create a placement in the Publisher API, obtain its public placement ID, and have an administrator approve it and its publisher account.

```html
<div id="sidebar-ad"></div>
<script src="https://YOUR-API/sdk/blog-ads.js"></script>
<script>
  BlogAds.mount({
    apiBase: "https://YOUR-API",
    placementId: "PUBLIC_PLACEMENT_ID",
    element: "#sidebar-ad",
    category: "technology",
    tag: "python",
    onError: console.warn
  });
</script>
```

The SDK uses a sandboxed iframe, labels the ad, sends impression only after >=50% visibility, and sends a click event capability on click. No admin credential is embedded. The server checks the exact registered Origin. Add the external site origin to `CORS_ORIGINS` and to the placement's `allowed_origins`. Test only with synthetic traffic.
