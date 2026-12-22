using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Http;
using System;
using System.Diagnostics;
using System.Threading.Tasks;

// Reboot is issued by WebBridge directly to the host OS, not through Core.
internal static class RestartEndpoints {
    public static void Map(WebApplication app, CoreState state) {
        app.MapPost("/api/restart", async () => {
            try {
                using var process = new Process {
                    StartInfo = new ProcessStartInfo("/usr/bin/sudo") {
                        UseShellExecute = false,
                        RedirectStandardError = true,
                        RedirectStandardOutput = true,
                        CreateNoWindow = true
                    }
                };
                process.StartInfo.ArgumentList.Add("-n");
                // A separate systemd timer survives this HTTP request and lets
                // PHP and the browser receive acknowledgment before shutdown.
                // The fixed unit name also prevents simultaneous reboot timers.
                foreach (string arg in new[] {
                    "/usr/bin/systemd-run", "--unit=sigcore-web-restart",
                    "--on-active=5s", "--timer-property=AccuracySec=1s", "--collect",
                    "/usr/bin/systemctl", "reboot", "--no-block"
                }) process.StartInfo.ArgumentList.Add(arg);
                if (!process.Start()) throw new InvalidOperationException("Unable to start reboot command.");
                var stderrTask = process.StandardError.ReadToEndAsync();
                var stdoutTask = process.StandardOutput.ReadToEndAsync();
                await process.WaitForExitAsync();
                string stderr = await stderrTask;
                await stdoutTask;
                if (process.ExitCode != 0) {
                    state.log.Error("Maintenance", "RestartFailed", $"OS reboot command exited {process.ExitCode}: {stderr}", "RestartEndpoints.cs");
                    return Results.Json(new { accepted = false, error = "OS could not schedule restart. Check WebBridge permissions or an existing restart request." }, statusCode: 500);
                }
                state.log.Info("Maintenance", "RestartRequested", "OS scheduled reboot in five seconds", "RestartEndpoints.cs");
                return Results.Json(new { accepted = true });
            } catch (Exception ex) {
                state.log.Error("Maintenance", "RestartFailed", ex.ToString(), "RestartEndpoints.cs");
                return Results.Json(new { error = "Unable to request device restart." }, statusCode: 500);
            }
        });
    }
}
