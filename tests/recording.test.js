import { expect, test } from "bun:test";
import { appleScript, main } from "../src/fayaaeditor/recording/prepare.js";

test("retains the Agent profile and workspace while checking focused application", () => {
  expect(appleScript).toContain('--profile-directory=\\"Agent\\" --new-tab');
  expect(appleScript).toContain("%{app-name}");
  expect(appleScript).toContain('windowId & " 1"');
  expect(appleScript).toContain('readyWindow("WezTerm")');
});

test("help and bad arguments never launch automation", () => {
  expect(main(["--help"])).toBe(0);
  expect(() => main(["unexpected"])).toThrow("Unexpected");
});
