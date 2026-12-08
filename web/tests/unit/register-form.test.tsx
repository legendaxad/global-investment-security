// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import { afterEach, describe, expect, it, vi } from "vitest";

import { RegisterForm } from "@/app/(auth)/register/register-form";
import { ApiError } from "@/lib/api";
import { errorKey } from "@/lib/errors";
import en from "@/messages/en.json";

const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn(), refresh: vi.fn() }) }));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  push.mockReset();
});

function wrap(ui: React.ReactNode) {
  return render(
    <NextIntlClientProvider locale="en" messages={en} timeZone="UTC">
      {ui}
    </NextIntlClientProvider>,
  );
}

function fill() {
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: "bob@example.com" } });
  fireEvent.change(screen.getByLabelText("Display name"), { target: { value: "Bob" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a-long-password" } });
  fireEvent.change(screen.getByLabelText("Confirm password"), { target: { value: "a-long-password" } });
}

describe("RegisterForm", () => {
  it("has no invite field when sign-up is open", () => {
    wrap(<RegisterForm mode="open" />);
    expect(screen.queryByLabelText("Invite code")).toBeNull();
  });

  it("asks for the invite code, pre-filled from the sign-up link, and sends it", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ id: "x" }), { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<RegisterForm mode="invite" initialInvite="K7QM-3XTA-9HWR-PZ4C" />);
    expect((screen.getByLabelText("Invite code") as HTMLInputElement).value).toBe("K7QM-3XTA-9HWR-PZ4C");
    fill();
    fireEvent.submit(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/login?registered=1"));
    const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(JSON.parse(init.body as string).invite_code).toBe("K7QM-3XTA-9HWR-PZ4C");
  });

  it("open sign-up still sends a code from a sign-up link (so the invite shows as used)", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ id: "x" }), { status: 201 }));
    vi.stubGlobal("fetch", fetchMock);
    wrap(<RegisterForm mode="open" initialInvite="K7QM-3XTA-9HWR-PZ4C" />);
    expect(screen.queryByLabelText("Invite code")).toBeNull();
    fill();
    fireEvent.submit(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(push).toHaveBeenCalled());
    const [, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(JSON.parse(init.body as string).invite_code).toBe("K7QM-3XTA-9HWR-PZ4C");
  });

  it("without a code, invite mode links to the access request form", () => {
    wrap(<RegisterForm mode="invite" />);
    expect(screen.getByRole("link", { name: "Request access" }).getAttribute("href")).toBe("/request-access");
  });

  it("won't submit in invite mode without a code", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    wrap(<RegisterForm mode="invite" />);
    fill();
    fireEvent.submit(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText("This field is required.")).toBeTruthy();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

it("maps the registration error codes to their own messages", () => {
  expect(errorKey(new ApiError(403, "invite_invalid", "A valid invite code is required to register"))).toBe("errors.invite_invalid");
  expect(errorKey(new ApiError(403, "registration_closed", "Registration is closed"))).toBe("errors.registration_closed");
});
