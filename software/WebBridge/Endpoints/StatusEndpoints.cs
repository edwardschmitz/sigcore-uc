using Microsoft.AspNetCore.Builder;
using Microsoft.AspNetCore.Http;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using SigCoreCommon;
using SigCoreCommon.Payloads;
using SigCoreCommon.Update;
using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
internal static class StatusEndpoints {
    public static void Map(WebApplication app, CoreState cache) {
        var core = cache.core;
        var log = cache.log;
        app.MapGet("/api/connection", () => {
            try {
                JObject response = new JObject {
                    ["state"] = core.ConnectionState.ToString(),
                    ["connected"] = core.ConnectionState == SigCoreConnectionState.Connected
                };
        
                return Results.Text(response.ToString(Formatting.None), "application/json");
            } catch (Exception ex) {
                log.Error("API", "ConnectionFailure",
                    $"/api/connection failed: {ex}", "Program.cs");
        
                JObject response = new JObject {
                    ["error"] = ex.Message
                };
        
                return Results.Text(
                    response.ToString(Formatting.None),
                    "application/json",
                    statusCode: StatusCodes.Status500InternalServerError);
            }
        });
        
        app.MapGet("/api/state", () => {
            try {
                JObject state;
        
                lock (cache.stateLock) {
                    state = new JObject {
                        ["connection"] = new JObject {
                            ["state"] = core.ConnectionState.ToString(),
                            ["connected"] = core.ConnectionState == SigCoreConnectionState.Connected
                        },
                        ["digitalInputs"] = ToBoolJArray(cache.digitalInputs),
                        ["analogInputs"] = ToDoubleJArray(cache.analogInputs),
                        ["relays"] = ToBoolJArray(cache.relays),
                        ["analogOutputs"] = new JObject {
                            ["values"] = ToDoubleJArray(cache.analogOutputs),
                            ["auto"] = ToBoolJArray(cache.analogOutputAuto)
                        },
                        ["pid"] = new JObject {
                            ["setPoints"] = ToDoubleJObject(cache.pidSetPoints),
                            ["processValues"] = ToDoubleJObject(cache.pidProcessValues),
                            ["outputs"] = ToDoubleJObject(cache.pidOutputs),
                            ["tolerances"] = ToDoubleJObject(cache.pidTolerances),
                            ["deviations"] = ToDoubleJObject(cache.pidDeviations),
                            ["auto"] = ToBoolJObject(cache.pidAuto),
                            ["rampTimes"] = ToDoubleJObject(cache.pidRampTimes),
                            ["rampTargets"] = ToDoubleJObject(cache.pidRampTargets),
                            ["rampEnabled"] = ToBoolJObject(cache.pidRampEnabled)
                        },
                        ["logger"] = new JObject {
                            ["status"] = cache.loggerStatus,
                            ["logging"] = cache.loggerActive
                        }
                    };
                }
        
                return Results.Text(state.ToString(Formatting.None), "application/json");
            } catch (Exception ex) {
                log.Error("API", "StateFailure",
                    $"/api/state failed: {ex}", "Program.cs");
        
                JObject response = new JObject {
                    ["error"] = ex.Message
                };
        
                return Results.Text(
                    response.ToString(Formatting.None),
                    "application/json",
                    statusCode: StatusCodes.Status500InternalServerError);
            }
        });
        
        app.MapGet("/api/logs", () => Results.Text("Device text logging has been retired. Use MySQL event logs.", statusCode: 410));

        // Dashboard network information; never expose the Wi-Fi pre-shared key.
        app.MapGet("/api/network", async () => {
            if (core.ConnectionState != SigCoreConnectionState.Connected)
                return Results.Json(new { error = "SigCore Core Server is not connected." }, statusCode: 503);

            try {
                var config = await core.GetNetworkConfigAsync();
                JObject source = config.ToJson();
                JObject response = new JObject {
                    ["hostname"] = source.Value<string>("hostname"),
                    ["ethernet"] = new JObject {
                        ["dhcpEnabled"] = source["ethernet"]?["dhcpEnabled"]?.DeepClone(),
                        ["ipAddress"] = source["ethernet"]?["ipAddress"]?.DeepClone(),
                        ["subnetMask"] = source["ethernet"]?["subnetMask"]?.DeepClone(),
                        ["gateway"] = source["ethernet"]?["gateway"]?.DeepClone(),
                        ["dns"] = source["ethernet"]?["dns"]?.DeepClone()
                    },
                    ["wifi"] = new JObject {
                        ["ssid"] = source["wifi"]?["ssid"]?.DeepClone(),
                        ["dhcpEnabled"] = source["wifi"]?["dhcpEnabled"]?.DeepClone(),
                        ["ipAddress"] = source["wifi"]?["ipAddress"]?.DeepClone(),
                        ["subnetMask"] = source["wifi"]?["subnetMask"]?.DeepClone(),
                        ["gateway"] = source["wifi"]?["gateway"]?.DeepClone(),
                        ["dns"] = source["wifi"]?["dns"]?.DeepClone()
                    }
                };
                return Results.Text(response.ToString(Formatting.None), "application/json");
            } catch (Exception ex) {
                log.Error("API", "NetworkFailure", $"/api/network failed: {ex}", "StatusEndpoints.cs");
                return Results.Json(new { error = "Unable to retrieve network configuration." }, statusCode: 502);
            }
        });

        app.MapGet("/api/status", async () => {
            if (core.ConnectionState != SigCoreConnectionState.Connected) {
                JObject response = new JObject {
                    ["error"] = "SigCore Core Server is not connected.",
                    ["state"] = core.ConnectionState.ToString()
                };
        
                return Results.Text(
                    response.ToString(Formatting.None),
                    "application/json",
                    statusCode: StatusCodes.Status503ServiceUnavailable);
            }
        
            try {
                JObject status = await core.GetStatusAsync();
                // The boot ID changes only after an OS reboot, not a service restart.
                try {
                    string bootId = File.ReadAllText("/proc/sys/kernel/random/boot_id").Trim();
                    if (Guid.TryParse(bootId, out _)) status["bootId"] = bootId;
                } catch (IOException) { }
                  catch (UnauthorizedAccessException) { }

                if (status["sections"] is JArray sections) {
                    JObject? sigcore = sections.OfType<JObject>()
                        .FirstOrDefault(s => s.Value<string>("section") == "SigCore");
                    var items = sigcore?["items"] as JArray;
                    string? ReadItem(string label) => items?.OfType<JObject>()
                        .FirstOrDefault(i => i.Value<string>("label") == label)?.Value<string>("data");
                    JObject? update = UpdateRuntimeStatus.Read(ReadItem("Version") ?? "", ReadItem("Revision") ?? "");
                    sections.Add(new JObject {
                        ["section"] = "Software Updates",
                        ["items"] = new JArray(
                            new JObject { ["label"] = "Update Status", ["data"] = update?.Value<string>("status") ?? "Waiting for updater status" },
                            new JObject { ["label"] = "Available Version", ["data"] = update?.Value<string>("availableVersion") ?? "Unavailable" })
                    });
                }
        
                return Results.Text(
                    status.ToString(Formatting.None),
                    "application/json");
            } catch (Exception ex) {
                log.Error("API", "StatusFailure",
                    $"/api/status failed: {ex}", "Program.cs");
        
                JObject response = new JObject {
                    ["error"] = ex.Message
                };
        
                return Results.Text(
                    response.ToString(Formatting.None),
                    "application/json",
                    statusCode: StatusCodes.Status502BadGateway);
            }
        });
    }
static JArray ToBoolJArray(bool[] values) {
    JArray result = new JArray();
    foreach (bool value in values)
        result.Add(value);
    return result;
}

static JArray ToDoubleJArray(double[] values) {
    JArray result = new JArray();
    foreach (double value in values)
        result.Add(value);
    return result;
}

static JObject ToDoubleJObject(Dictionary<uint, double> values) {
    JObject result = new JObject();
    foreach (KeyValuePair<uint, double> pair in values)
        result[pair.Key.ToString()] = pair.Value;
    return result;
}

static JObject ToBoolJObject(Dictionary<uint, bool> values) {
    JObject result = new JObject();
    foreach (KeyValuePair<uint, bool> pair in values)
        result[pair.Key.ToString()] = pair.Value;
    return result;
}


}
