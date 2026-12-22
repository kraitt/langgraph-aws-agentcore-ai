import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { ConfirmDialog, StatusBadge } from "./ui";

afterEach(cleanup);

it("puts the focus on Cancel, and cancels on Escape", () => {
  const onCancel = vi.fn();
  const onConfirm = vi.fn();
  render(
    <ConfirmDialog
      title="Save these changes?"
      confirmLabel="Save"
      onConfirm={onConfirm}
      onCancel={onCancel}
    >
      <p>One change.</p>
    </ConfirmDialog>,
  );
  const dialog = screen.getByRole("dialog", { name: "Save these changes?" });
  expect(dialog.getAttribute("aria-modal")).toBe("true");
  expect(document.activeElement).toBe(
    screen.getByRole("button", { name: "Cancel" }),
  );
  fireEvent.keyDown(window, { key: "Enter" });
  expect(onCancel).not.toHaveBeenCalled();
  fireEvent.keyDown(window, { key: "Escape" });
  expect(onCancel).toHaveBeenCalledOnce();
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
  expect(onConfirm).toHaveBeenCalledOnce();
});

it("gives a status a color and a word", () => {
  render(<StatusBadge tone="raspberry" label="Rolled back" />);
  const badge = screen.getByText("Rolled back");
  expect(badge.className).toBe("pill tone-raspberry");
});
