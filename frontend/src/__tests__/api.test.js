import { beforeEach, describe, expect, it, vi } from "vitest";

const mkRes = (status, body, date) => ({
  ok: status >= 200 && status < 300, status, statusText: "x",
  headers: { get: (h) => (h.toLowerCase() === "date" ? date || null : null) },
  json: async () => body,
});

describe("auth token storage (Remember me)", () => {
  beforeEach(() => vi.resetModules());
  it("remember=true keeps the token across browser restarts (localStorage)", async () => {
    const { auth } = await import("../api.js");
    auth.set("tok-1", true);
    expect(localStorage.getItem("aura_token") ?? Object.values(localStorage)[0]).toBeTruthy();
    expect(auth.token).toBe("tok-1");
  });
  it("remember=false keeps the token only for this tab (sessionStorage) and clears the persistent copy", async () => {
    const { auth } = await import("../api.js");
    auth.set("old", true);
    auth.set("tok-2", false);
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(1);
    expect(auth.token).toBe("tok-2");
  });
  it("logout clears both stores", async () => {
    const { auth } = await import("../api.js");
    auth.set("a", true); auth.set(null);
    expect(auth.token).toBeNull();
  });
});

describe("api()", () => {
  beforeEach(() => vi.resetModules());
  it("sends the bearer token and drops empty params", async () => {
    const { api, auth } = await import("../api.js");
    auth.set("T", true);
    const f = vi.fn(async () => mkRes(200, { ok: 1 }));
    vi.stubGlobal("fetch", f);
    await api("/x", { params: { a: 1, b: "", c: undefined, d: null } });
    expect(f.mock.calls[0][0]).toBe("/api/x?a=1");
    expect(f.mock.calls[0][1].headers.Authorization).toBe("Bearer T");
  });
  it("turns validation errors into a readable message", async () => {
    const { api } = await import("../api.js");
    vi.stubGlobal("fetch", vi.fn(async () => mkRes(422, { detail: [{ loc: ["body", "phone"], msg: "bad phone" }] })));
    await expect(api("/contacts", { method: "POST", body: {} })).rejects.toThrow("phone: bad phone");
  });
  it("reports the server as unreachable instead of crashing", async () => {
    const { api } = await import("../api.js");
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));
    await expect(api("/health")).rejects.toThrow(/Cannot reach/);
  });
  it("learns server clock skew from the Date header", async () => {
    const { api, serverNow } = await import("../api.js");
    const serverTime = new Date(Date.now() + 10 * 60000);                 // phone clock is 10 min slow
    vi.stubGlobal("fetch", vi.fn(async () => mkRes(200, {}, serverTime.toUTCString())));
    await api("/health");
    expect(Math.abs(serverNow() - serverTime.getTime())).toBeLessThan(2000);
  });
});

describe("searchPlaces with MapTiler", () => {
  it("drops non-Indian Photon results and sorts far-away matches last", async () => {
    const { searchPlaces } = await import("../api.js");
    vi.stubGlobal("fetch", vi.fn(async (url) => String(url).startsWith("/api/config/map")
      ? mkRes(200, { geocoder: "photon", geocoder_url: "https://photon.example/api/" })
      : mkRes(200, { features: [
        { geometry: { coordinates: [-84.2, 33.85] }, properties: { name: "Location", city: "Tucker", countrycode: "US" } },
        { geometry: { coordinates: [77.59, 12.97] }, properties: { name: "Ameerpet Bengaluru road", countrycode: "IN" } },
        { geometry: { coordinates: [78.4482, 17.4375] }, properties: { name: "Ameerpet", city: "Hyderabad", countrycode: "IN" } },
      ] })));
    const r = await searchPlaces("ameerpet", { lat: 17.493, lon: 78.398 });
    expect(r.map((x) => x.name)).toEqual(["Ameerpet", "Ameerpet Bengaluru road"]);
  });
  beforeEach(() => vi.resetModules());
  it("calls the MapTiler geocoder with proximity and parses features", async () => {
    const { searchPlaces } = await import("../api.js");
    const calls = [];
    vi.stubGlobal("fetch", vi.fn(async (url) => {
      calls.push(String(url));
      if (String(url).startsWith("/api/config/map"))
        return mkRes(200, { geocoder: "maptiler", geocoder_url: "https://api.maptiler.com/geocoding/{q}.json?key=K" });
      return mkRes(200, { features: [{ center: [77.6, 12.97], text: "MG Road", place_name: "MG Road, Bengaluru, India" }] });
    }));
    const r = await searchPlaces("mg road", { lat: 12.97, lon: 77.59 });
    const geo = calls.find((u) => u.includes("maptiler"));
    expect(geo).toContain("/geocoding/mg%20road.json?key=K&");
    expect(geo).toContain("proximity=77.59000%2C12.97000");
    expect(geo).toContain("country=in");                                     // India only – no US results
    expect(r).toHaveLength(1);
    expect(r[0]).toMatchObject({ name: "MG Road", sub: "Bengaluru, India", lat: 12.97, lon: 77.6 });
    expect(r[0].distance_km).toBeCloseTo(1.08, 1);                          // distance from the user is shown
  });
  it("explains a 403 from the geocoder as a key problem", async () => {
    const { searchPlaces } = await import("../api.js");
    vi.stubGlobal("fetch", vi.fn(async (url) => String(url).startsWith("/api/config/map")
      ? mkRes(200, { geocoder: "maptiler", geocoder_url: "https://api.maptiler.com/geocoding/{q}.json?key=K" })
      : mkRes(403, {})));
    await expect(searchPlaces("x")).rejects.toThrow(/HTTP 403.*API key/);
  });
});
