import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { FakeCallOverlay } from "../components/SafetyTools.jsx";
import {
  cachedSosContacts, cacheSosContacts, clearDeviceSafetyData, makeShakeDetector, pendingSos, queueSos, smsLink, sosText,
} from "../safetytools.js";

describe("shake detector", () => {
  it("fires after 4 strong jolts inside the window", () => {
    const d = makeShakeDetector();
    let fired = false, t = 0;
    for (let i = 0; i < 10; i++) { t += 150; fired = d(i % 2 ? 20 : -20, 0, 9.8, t) || fired; }
    expect(fired).toBe(true);
  });
  it("ignores walking / normal handling (small accelerations)", () => {
    const d = makeShakeDetector();
    let fired = false;
    for (let t = 0; t < 10000; t += 50) fired = d(Math.sin(t / 300) * 4, Math.cos(t / 250) * 3, 9.8, t) || fired;
    expect(fired).toBe(false);
  });
  it("ignores jolts spread out over a long time", () => {
    const d = makeShakeDetector();
    let fired = false, t = 0;
    for (let i = 0; i < 8; i++) { t += 1500; fired = d(i % 2 ? 20 : -20, 0, 9.8, t) || fired; }
    expect(fired).toBe(false);
  });
  it("has a cooldown so one shake can't fire twice", () => {
    const d = makeShakeDetector();
    let n = 0, t = 0;
    for (let i = 0; i < 20; i++) { t += 150; if (d(i % 2 ? 20 : -20, 0, 9.8, t)) n++; }
    expect(n).toBe(1);
  });
});

describe("offline SOS helpers", () => {
  beforeEach(() => localStorage.clear());
  it("caches only SOS contacts that have a phone number", () => {
    cacheSosContacts([{ name: "A", phone: "+91 90000 00001", notify_on_sos: 1 }, { name: "B", phone: null, notify_on_sos: 1, email: "b@x" },
      { name: "C", phone: "+91 9000000003", notify_on_sos: 0 }]);
    expect(cachedSosContacts()).toEqual([{ name: "A", phone: "+91 90000 00001" }]);
    clearDeviceSafetyData();
    expect(cachedSosContacts()).toEqual([]);
  });
  it("builds an SMS link with cleaned numbers and an encoded message", () => {
    const l = smsLink(["+91 90000 00001", "(+91) 9000-000002"], "Help & location");
    expect(l.startsWith("sms:+919000000001,+919000000002")).toBe(true);
    expect(l).toContain("body=Help%20%26%20location");
  });
  it("SOS text says whether the location is GPS or manual and never invents one", () => {
    expect(sosText("Asha", { lat: 12.97, lon: 77.59, source: "gps", at: Date.now() })).toMatch(/GPS.*openstreetmap\.org\/\?mlat=12\.97000&mlon=77\.59000/);
    expect(sosText("Asha", { lat: 12.97, lon: 77.59, source: "manual", at: Date.now() })).toContain("chosen manually");
    expect(sosText("Asha", null)).toContain("location is not available");
  });
  it("queued SOS expires after an hour (too old to auto-send)", () => {
    queueSos({ lat: 1, lon: 2 });
    expect(pendingSos().body).toEqual({ lat: 1, lon: 2 });
    localStorage.setItem("aura_pending_sos", JSON.stringify({ body: {}, pressed_at: new Date(Date.now() - 2 * 3600e3).toISOString() }));
    expect(pendingSos()).toBeNull();
  });
});

describe("FakeCallOverlay", () => {
  it("rings after the delay, can be answered and ended", () => {
    vi.useFakeTimers();
    const end = vi.fn();
    render(<FakeCallOverlay call={{ name: "Mom", delay: 10 }} onEnd={end} />);
    expect(screen.queryByText("Incoming call")).toBeNull();
    act(() => { vi.advanceTimersByTime(10000); });
    expect(screen.getByText("Incoming call")).toBeInTheDocument();
    expect(screen.getByText("Mom")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Accept"));
    act(() => { vi.advanceTimersByTime(3000); });
    expect(screen.getByText("0:03")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("End call"));
    expect(end).toHaveBeenCalled();
    vi.useRealTimers();
  });
});
