using SigCoreCommon;
using Newtonsoft.Json.Linq;

static void Check(bool value, string message)
{
    if (!value) throw new Exception("FAIL: " + message);
    Console.WriteLine("PASS: " + message);
}

// Exercise the actual Core delta packer and client dispatcher without hardware.
var pid = new PID_LOOP.Config { Enabled = false, SP = 12.5, PVMin = 0,
    PVMax = 100, OutputMin = 0, OutputMax = 5 };
var initial = pid.PackCurVals() ?? throw new Exception("Missing initial PID values.");
Check(initial.Value<double>("pvMax") == 100 && initial.Value<double>("outputMax") == 5,
    "PID initial notification includes operating ranges even when disabled");
Check(pid.PackCurVals() == null, "unchanged PID values do not produce another notification");
pid.PVMin = -10; pid.PVMax = 200; pid.OutputMin = 1; pid.OutputMax = 10;
pid.SP = 85; pid.Tol = 2; pid.RampTimeSec = 30; pid.RampTarget = 90; pid.Ramp = true; pid.Auto = false;
var delta = pid.PackCurVals() ?? throw new Exception("Missing PID delta.");
using var client = new SigCoreSystem();
var received = new Dictionary<string, double>();
void Capture(uint channel, string field, double value)
{
    Check(channel == 2, "PID delta preserves channel identity");
    received[field] = value;
}
client.PIDPVMinChanged += (n, v) => Capture(n, "PVMin", v);
client.PIDPVMaxChanged += (n, v) => Capture(n, "PVMax", v);
client.PIDOutputMinChanged += (n, v) => Capture(n, "OutputMin", v);
client.PIDOutputMaxChanged += (n, v) => Capture(n, "OutputMax", v);
client.PIDSPChanged += (n, v) => Capture(n, "SP", v);
client.PIDTolChanged += (n, v) => Capture(n, "Tol", v);
client.PIDRampTimeChanged += (n, v) => Capture(n, "RampTime", v);
client.PIDRampTargetChanged += (n, v) => Capture(n, "RampTarget", v);
client.PIDAutoChanged += (n, v) => Capture(n, "Auto", v ? 1 : 0);
client.PIDRampChanged += (n, v) => Capture(n, "Ramp", v ? 1 : 0);
client.HandlePIDCurValChangeAlert(new JObject { ["channel"] = 2, ["values"] = delta }, 0, null!);
Check(received.Count == 10 && received["PVMin"] == -10 && received["PVMax"] == 200 &&
    received["OutputMin"] == 1 && received["OutputMax"] == 10 && received["SP"] == 85 &&
    received["Tol"] == 2 && received["RampTime"] == 30 && received["RampTarget"] == 90 &&
    received["Auto"] == 0 && received["Ramp"] == 1,
    "PID operating and range changes propagate through the existing notification protocol");
Check(pid.PackCurVals() == null, "PID notification remains change-only after update");

Check(typeof(SigCoreSystem).Assembly != typeof(PID_LOOP).Assembly, "Client and hardware are separate assemblies");

// Exercise the actual Launcher release-selection logic with isolated state files.
var fixture = Path.Combine(Path.GetTempPath(), "sigcore-major-test-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(fixture);
try {
    var state = new SigCoreCommon.Update.ReleaseStateStore(
        Path.Combine(fixture, "releases.json"), Path.Combine(fixture, "releases.lock"));
    state.AddVersion("2.0.29", SigCoreCommon.Update.ReleaseDisposition.Good);
    state.AddVersion("3.0.0", SigCoreCommon.Update.ReleaseDisposition.Good);
    state.AddVersion("3.0.1", SigCoreCommon.Update.ReleaseDisposition.Ready);
    state.AddVersion("4.0.0", SigCoreCommon.Update.ReleaseDisposition.Ready);
    var manager = new SigCoreLauncher.ReleaseManager(state, 3);
    Check(manager.SelectHighestEligible().Version == "3.0.1", "Launcher selects only eligible releases in installed major");
    Check(manager.SelectHighestGood().Version == "3.0.0", "Launcher only rolls back within installed major");
    state.SetDisposition("3.0.1", SigCoreCommon.Update.ReleaseDisposition.Failed);
    state.SetDisposition("3.0.0", SigCoreCommon.Update.ReleaseDisposition.Failed);
    bool selectionBlocked = false;
    try { manager.SelectHighestEligible(); } catch (InvalidOperationException) { selectionBlocked = true; }
    Check(selectionBlocked, "Launcher cannot activate another major when no 3.x release remains");
    bool fallbackBlocked = false;
    try { manager.SelectHighestGood(); } catch (InvalidOperationException) { fallbackBlocked = true; }
    Check(fallbackBlocked, "Launcher fails closed rather than restarting legacy 2.x AutomationService");
    bool activationBlocked = false;
    try { manager.Activate(state.FindVersion("2.0.29")!); } catch (InvalidOperationException) { activationBlocked = true; }
    Check(activationBlocked, "Explicit activation of another major is rejected before touching the filesystem");
} finally {
    Directory.Delete(fixture, recursive: true);
}
