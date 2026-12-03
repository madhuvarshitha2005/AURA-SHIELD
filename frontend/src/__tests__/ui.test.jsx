import { act, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Countdown, DeliveryStatus, RiskBadge } from "../components/ui.jsx";

describe("RiskBadge", () => {
  it("shows 'Insufficient Data' instead of inventing a level", () => {
    render(<RiskBadge level={null} />);
    expect(screen.getByText("Insufficient Data")).toBeInTheDocument();
  });
  it("shows the level and rounded score", () => {
    render(<RiskBadge level="High" score={71.6} />);
    expect(screen.getByText(/High · 72/)).toBeInTheDocument();
  });
});

describe("DeliveryStatus never overstates delivery", () => {
  it.each([
    ["delivered", "Delivered"],
    ["accepted", "Accepted by provider"],
    ["sent", "Sent · not confirmed"],
    ["failed", "Failed"],
    ["undelivered", "Undelivered"],
    ["no_provider", "Not delivered (no provider)"],
    ["no_channel", "No phone/e-mail"],
  ])("%s → %s", (status, label) => {
    render(<DeliveryStatus status={status} />);
    expect(screen.getByText(label)).toBeInTheDocument();
    if (status !== "delivered") expect(screen.queryByText("Delivered")).toBeNull();
  });
});

describe("Countdown", () => {
  it("counts down and shows overdue time with a + sign", () => {
    vi.useFakeTimers();
    const to = new Date(Date.now() + 65_000).toISOString();
    render(<Countdown to={to} />);
    expect(screen.getByText("1:05")).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(70_000); });
    expect(screen.getByText("+0:05")).toBeInTheDocument();
    vi.useRealTimers();
  });
});
