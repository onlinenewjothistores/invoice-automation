import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { Label } from "@/components/ui/label";
import { PasswordInput } from "@/components/ui/password-input";

describe("PasswordInput eye button", () => {
  it("hides the password by default and toggles it with the eye button", async () => {
    render(<><Label htmlFor="pw">Password</Label><PasswordInput id="pw" defaultValue="secret" /></>);
    const input = screen.getByLabelText("Password");
    expect(input).toHaveAttribute("type", "password");
    await userEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(input).toHaveAttribute("type", "text");
    await userEvent.click(screen.getByRole("button", { name: "Hide password" }));
    expect(input).toHaveAttribute("type", "password");
  });
});
