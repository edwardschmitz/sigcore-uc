using SigCoreCommon;
using SigCoreServer;
using Newtonsoft.Json.Linq;
using SigCoreCommon.Update;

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

// Verify fresh subscribers receive a complete protocol snapshot, even if
// every channel is stationary. No board, network, or output writes.
var baseline = SubscriptionSnapshot.Capture(
    ch => ch == 7, ch => ch + 0.125, ch => ch == 5,
    ch => (ch + 0.25, ch == 0),
    ch => new JObject { ["channel"] = ch, ["values"] = new JObject {
        ["sp"] = 42, ["pv"] = 41, ["out"] = 3.0, ["auto"] = false,
        ["dev"] = 1, ["tol"] = 2, ["rampTime"] = 30, ["rampTarget"] = 43,
        ["ramp"] = false, ["pvMin"] = 0, ["pvMax"] = 100,
        ["outputMin"] = 0, ["outputMax"] = 5
    }},
    () => "Idle", () => false);
Check(baseline.Count == 19, "Initial snapshot contains 19 existing protocol messages");
using var snapshotClient = new SigCoreSystem();
bool[]? receivedDin = null;
double[]? receivedAin = null;
var receivedRelays = new Dictionary<uint, bool>();
var receivedAout = new Dictionary<uint, double>();
var receivedSetPoints = new Dictionary<uint, double>();
string? receivedLogger = null;
snapshotClient.DigitalInChanged += v => receivedDin = v;
snapshotClient.AnalogInChanged += v => receivedAin = v;
snapshotClient.RelayChanged += (n, v) => receivedRelays[n] = v;
snapshotClient.AnalogOutChanged += (n, v, a) => receivedAout[n] = v;
snapshotClient.PIDSPChanged += (n, v) => receivedSetPoints[n] = v;
snapshotClient.LoggerStatusChanged += (v, active) => receivedLogger = v;
foreach (var notification in baseline)
    SigCoreProtocol.Decode(SigCoreProtocol.Encode(notification)).Dispatch(snapshotClient, null!);
Check(receivedDin is { Length: 8 } && receivedDin[7],
    "Stationary DIN snapshot dispatches all eight inputs");
Check(receivedAin is { Length: 4 } && receivedAin[3] == 3.125,
    "Stationary AIN snapshot dispatches all four inputs");
Check(receivedRelays.Count == 8 && receivedRelays[5] &&
      receivedAout.Count == 4 && receivedAout[3] == 3.25,
    "Initial relay and analog output feedback is complete");
Check(receivedSetPoints.Count == 4 && receivedSetPoints.Values.All(v => v == 42) &&
      receivedLogger == "Idle",
    "All unchanged PID setpoints and logging status are delivered");

var testSession = new SnapshotTestSession();
var subscription = new SubscriptionDelivery(testSession, () => testSession.Close());
var firstDelta = SigCoreMessage.CreateRelayChangeAlert(5, false);
var secondDelta = SigCoreMessage.CreateRelayChangeAlert(5, true);
await subscription.PublishAsync(firstDelta);
Check(testSession.Messages.Count == 0, "Notifications wait until baseline delivery");
testSession.OnSend = msg => {
    if (ReferenceEquals(msg, baseline[0]))
        subscription.PublishAsync(secondDelta).GetAwaiter().GetResult();
};
Check(await subscription.SendInitialAsync(baseline), "Complete baseline delivery succeeds");
Check(testSession.Messages.SequenceEqual(baseline.Concat(new[] { firstDelta, secondDelta })),
    "Concurrent notifications follow baseline in order");
var latestDelta = SigCoreMessage.CreateRelayChangeAlert(5, false);
await subscription.PublishAsync(latestDelta);
Check(ReferenceEquals(testSession.Messages.Last(), latestDelta), "Steady-state deltas still pass through");
var lateSession = new SnapshotTestSession();
var lateSubscription = new SubscriptionDelivery(lateSession, () => lateSession.Close());
Check(await lateSubscription.SendInitialAsync(baseline) &&
      lateSession.Messages.SequenceEqual(baseline),
    "A later subscriber gets its own independent complete baseline");
var slowSession = new SnapshotTestSession();
var slowSubscription = new SubscriptionDelivery(slowSession, () => slowSession.Close());
for (int n = 0; n <= SubscriptionDelivery.MaxPending; n++)
    await slowSubscription.PublishAsync(firstDelta);
Check(!slowSession.IsConnected && !await slowSubscription.SendInitialAsync(baseline),
    "A stalled initial subscription is disconnected rather than dropping deltas");

Check(UpdateRuntimeStatus.Compare("3.0.0", "2.0.29") == UpdateVersionRelation.Older,
    "Older major feed cannot trigger automatic downgrade");
Check(UpdateRuntimeStatus.Compare("3.0.2", "3.0.1") == UpdateVersionRelation.Older,
    "Older same-major feed cannot trigger automatic downgrade");
Check(UpdateRuntimeStatus.Compare("3.0.0", "3.0.0") == UpdateVersionRelation.Current,
    "Equal release requires no update");
Check(UpdateRuntimeStatus.Compare("3.0.0", "4.0.0") == UpdateVersionRelation.NewMajor,
    "New major requires manual installer");
Check(UpdateRuntimeStatus.Compare("3.0.0", "3.0.1") == UpdateVersionRelation.NewerCompatible,
    "Newer compatible release remains eligible");
Check(UpdateRuntimeStatus.Compare("3.0.0", "invalid") == UpdateVersionRelation.Invalid,
    "Malformed version is ineligible");
string statusPath = Path.Combine(Path.GetTempPath(), "sigcore-status-" + Guid.NewGuid().ToString("N") + ".json");
try {
    Check(UpdateRuntimeStatus.Read("3.0.0", "revB", statusPath) == null, "Absent update status is not fabricated");
    UpdateRuntimeStatus.Publish("3.0.0", "revB", "Up to date", "None", statusPath);
    Check(UpdateRuntimeStatus.Read("3.0.0", "revB", statusPath)?.Value<string>("status") == "Up to date",
        "Update status is published and read atomically");
    Check(UpdateRuntimeStatus.Read("2.0.29", "revB", statusPath) == null &&
          UpdateRuntimeStatus.Read("3.0.0", "revA", statusPath) == null,
        "Update status from other releases or revisions is rejected");
    var expired = JObject.Parse(File.ReadAllText(statusPath));
    expired["updatedUnixSeconds"] = DateTimeOffset.UtcNow.AddHours(-1).ToUnixTimeSeconds();
    File.WriteAllText(statusPath, expired.ToString());
    Check(UpdateRuntimeStatus.Read("3.0.0", "revB", statusPath) == null, "Expired update status is rejected");
    File.WriteAllText(statusPath, "malformed");
    Check(UpdateRuntimeStatus.Read("3.0.0", "revB", statusPath) == null, "Malformed update status is rejected");
} finally { File.Delete(statusPath); }

sealed class SnapshotTestSession : ISession {
    public uint SessionID { get; set; }
    public bool IsCommander { get; set; }
    public bool IsConnected { get; private set; } = true;
    public List<SigCoreMessage> Messages { get; } = new();
    public Action<SigCoreMessage>? OnSend;
    public Task Send(SigCoreMessage message) {
        Messages.Add(message);
        OnSend?.Invoke(message);
        return Task.CompletedTask;
    }
    public Task SendOrDiscard(SigCoreMessage message) => Send(message);
    public void Close() => IsConnected = false;
}
