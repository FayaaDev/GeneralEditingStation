#!/usr/bin/env bun
import { fileURLToPath } from "node:url";

// Window geometry, not recording resolution: browser decorations remain visible.
export const appleScript = String.raw`
tell application "Finder"
    set {screenLeft, screenTop, screenRight, screenBottom} to bounds of window of desktop
end tell
set newHeight to (screenBottom - screenTop) - 80
if newHeight is less than 1 then error "Display is too small"
set newWidth to round (newHeight * 9 / 16)
set newLeft to screenLeft + ((screenRight - screenLeft - newWidth) div 2)
set newTop to screenTop + 40

on aerospace(command)
    return do shell script "PATH=/opt/homebrew/bin:/usr/local/bin:$PATH aerospace " & command
end aerospace

on readyWindow(appName)
    repeat 40 times
        tell application "System Events"
            if exists process appName then
                tell process appName
                    if (count of windows) > 0 then
                        set frontmost to true
                        exit repeat
                    end if
                end tell
            end if
        end tell
        delay 0.25
    end repeat
    tell application "System Events"
        if not (exists process appName) then error appName & " did not open"
        tell process appName
            if (count of windows) is 0 then error appName & " has no window"
            set frontmost to true
        end tell
    end tell
    repeat 20 times
        set owner to aerospace("list-windows --focused --format '%{app-name}'")
        if owner is appName then
            set windowId to aerospace("list-windows --focused --format '%{window-id}'")
            if windowId is not "" then return windowId
        end if
        delay 0.25
    end repeat
    error "Could not focus the requested " & appName & " window"
end readyWindow

on floatWindow(windowId)
    aerospace("layout --window-id " & windowId & " floating")
    aerospace("move-node-to-workspace --focus-follows-window --window-id " & windowId & " 1")
    aerospace("focus --window-id " & windowId)
end floatWindow

do shell script "open -a \"Google Chrome\" --args --profile-directory=\"Agent\" --new-tab"
set chromeId to readyWindow("Google Chrome")
floatWindow(chromeId)
tell application "Google Chrome"
    set bounds of front window to {newLeft, newTop, newLeft + newWidth, newTop + newHeight}
end tell

do shell script "open -na WezTerm"
set terminalId to readyWindow("WezTerm")
floatWindow(terminalId)
tell application "System Events"
    tell process "WezTerm"
        set size of front window to {newWidth, newHeight}
        set position of front window to {newLeft, newTop}
        set actualSize to size of front window
    end tell
end tell
aerospace("focus --window-id " & terminalId)
return "Prepared Chrome and WezTerm on workspace 1. Requested outer size: " & newWidth & "x" & newHeight & ". WezTerm reports: " & item 1 of actualSize & "x" & item 2 of actualSize
`;

export function main(args = process.argv.slice(2)) {
  if (args.includes("--help") || args.includes("-h")) {
    console.log("tiktok record\nPrepare Chrome (Agent profile) and WezTerm as 9:16 windows on AeroSpace workspace 1.\nDoes not start capture. Requires macOS Automation/Accessibility permissions.");
    return 0;
  }
  if (args.length) throw new Error("Unexpected recording argument; use tiktok record --help");
  if (process.platform !== "darwin") throw new Error("Recording preparation requires macOS");
  const result = Bun.spawnSync(["osascript", "-e", appleScript], { stdout: "inherit", stderr: "pipe" });
  if (result.exitCode !== 0) throw new Error(new TextDecoder().decode(result.stderr).trim() || "Recording preparation failed");
  console.log("Ready for you to start recording. Capture has not been started.");
  return 0;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  try { process.exitCode = main(); }
  catch (error) { console.error(error.message); process.exitCode = 1; }
}
