import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import ContactForm from "../components/ContactForm.jsx";

const res = (status, body) => ({ ok: status < 300, status, statusText: "x", headers: { get: () => null }, json: async () => body });

describe("ContactForm", () => {
  it("requires a phone or e-mail before saving", async () => {
    const f = vi.fn();
    vi.stubGlobal("fetch", f);
    render(<ContactForm onSaved={() => {}} />);
    fireEvent.change(screen.getByPlaceholderText("e.g. Asha Rao"), { target: { value: "Asha" } });
    fireEvent.submit(screen.getByPlaceholderText("e.g. Asha Rao").closest("form"));
    expect(await screen.findByText(/Add a phone number or an e-mail/)).toBeInTheDocument();
    expect(f).not.toHaveBeenCalled();
  });
  it("posts the contact and reports server errors (e.g. duplicate)", async () => {
    const f = vi.fn(async () => res(409, { detail: "A contact with this phone number already exists" }));
    vi.stubGlobal("fetch", f);
    const saved = vi.fn();
    render(<ContactForm onSaved={saved} />);
    fireEvent.change(screen.getByPlaceholderText("e.g. Asha Rao"), { target: { value: "Asha" } });
    fireEvent.change(screen.getByPlaceholderText("+91 98xxxxxxxx"), { target: { value: "+91 9000000001" } });
    fireEvent.submit(screen.getByPlaceholderText("e.g. Asha Rao").closest("form"));
    await waitFor(() => expect(f).toHaveBeenCalled());
    const [url, opts] = f.mock.calls[0];
    expect(url).toBe("/api/contacts");
    expect(JSON.parse(opts.body)).toMatchObject({ name: "Asha", phone: "+91 9000000001", email: null });
    expect(await screen.findByText(/already exists/)).toBeInTheDocument();
    expect(saved).not.toHaveBeenCalled();
  });
});
