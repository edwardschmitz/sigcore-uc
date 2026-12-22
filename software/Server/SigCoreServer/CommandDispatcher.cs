using Newtonsoft.Json.Linq;
using SigCoreCommon;
using SigCoreCommon.Payloads;
using System;
using System.Collections.Concurrent;
using System.Runtime.CompilerServices;
using System.Threading.Tasks;
using Tmds.Linux;

namespace SigCoreServer {
    public class CommandDispatcher : IDispatcher {
        HardwareManager hardwareManager;
        OsManager osManager;

        private readonly ConcurrentDictionary<ISession, SubscriptionDelivery> _subscribers = new ConcurrentDictionary<ISession, SubscriptionDelivery>();
        private static readonly Log _log = new Log();

        public CommandDispatcher(HardwareManager hwMan, OsManager osMan) {
            hardwareManager = hwMan;
            osManager = osMan;
        }





        public SigCoreMessage HandleAck(JObject payload, ulong msgId, ISession session) {
            return null;
        }

        public SigCoreMessage HandleFactoryResetResult(JObject payload, ulong msgId, ISession session) {
            return null;
        }

        public SigCoreMessage HandleConnect(JObject payload, ulong msgId, ISession session) {
            int version = payload.Value<int>("version");
            return SigCoreMessage.CreateConnectResult(msgId, version);
        }

        public SigCoreMessage HandleError(JObject payload, ulong msgId, ISession session) {
            _log.Warn("Protocol", "ClientErrorReceived", payload?.ToString() ?? "Client sent an empty error payload.");
            return null;
        }

        public SigCoreMessage HandlePing(JObject payload, ulong msgId, ISession session) {
            return SigCoreMessage.CreatePong(msgId);
        }

        public SigCoreMessage HandleSetRelay(JObject payload, ulong msgId, ISession session) {

            uint channel = payload.Value<uint>("channel");
            bool state = payload.Value<bool>("state");

            hardwareManager.SetRelay(channel, state);
            return null;
        }

        public SigCoreMessage HandlePong(JObject payload, ulong msgId, ISession session) {
            return null;
        }

        public SigCoreMessage HandleGetAnalogIn(JObject payload, ulong msgId, ISession session) {
            uint channel = payload.Value<uint>("channel");
            double val = hardwareManager.GetAnalogIn(channel);
            SigCoreMessage msg = SigCoreMessage.CreateAnalogInValue(msgId, channel, val);
            return msg;
        }


        public SigCoreMessage HandleGetAInConfig(JObject payload, ulong msgID, ISession session) {
            uint channel = payload.Value<uint>("channel");
            AInConfigPayload configPayload = hardwareManager.GetAnalogInConfig(channel);

            return SigCoreMessage.CreateAInConfig(msgID, configPayload);
        }

        public SigCoreMessage HandleGetDIn(JObject payload, ulong msgID, ISession session) {
            uint channel = payload.Value<uint>("channel");
            bool state = hardwareManager.GetDIn(channel);

            return SigCoreMessage.CreateDIn(msgID, channel, state);
        }


        public SigCoreMessage HandleGetAOut(JObject payload, ulong msgID, ISession session) {
            uint channel = payload.Value<uint>("channel");
            (double val, bool auto)  val = hardwareManager.GetAOutValue(channel);

            return SigCoreMessage.CreateAOut(msgID, channel, val.val, val.auto);
        }

        public SigCoreMessage HandleSetAOut(JObject payload, ulong msgID, ISession session) {
            uint channel = payload.Value<uint>("channel");
            double val = payload.Value<double>("value");

            hardwareManager.SetAOutValue(channel, val);
            return null;
        }
        public SigCoreMessage HandleGetAOutConfig(JObject payload, ulong msgID, ISession session) {
            uint channel = payload.Value<uint>("channel");
            AOutConfigPayload config = hardwareManager.GetAOutConfig(channel);
            return SigCoreMessage.CreateAOutConfig(msgID, config.ToJson());
        }

        public SigCoreMessage HandleSetAOutConfig(JObject payload, ulong msgID, ISession session) {
            AOutConfigPayload config = new AOutConfigPayload(payload);
            hardwareManager.SetAOutConfig(config);
            return null;
        }

        public SigCoreMessage HandleSetAInConfig(JObject payload, ulong msgId, ISession session) {
            AInConfigPayload Payload = new AInConfigPayload(payload);
            hardwareManager.SetAInConfig(Payload); 
            return null;
        }

        public SigCoreMessage HandleGetGlobalConfig(JObject payload, ulong msgId, ISession session) {
            SystemConfigPayload p = hardwareManager.GetGlobalConfig();
            SigCoreMessage msg = SigCoreMessage.CreateGlobalConfig(msgId, p.ToJson());
            return msg;
        }

        public SigCoreMessage HandleSetGlobalConfig(JObject payload, ulong msgId, ISession session) {
            SystemConfigPayload config = new SystemConfigPayload(payload);

            hardwareManager.ApplyGlobalConfig(config);
            return null;
        }


        public SigCoreMessage HandleSetNetworkConfig(JObject payload, ulong msgId, ISession session) {
            NetworkSettingsPayload p = new NetworkSettingsPayload(payload);

                // Persist the network settings
            hardwareManager.SetNetworkConfig(p);

                // Apply the settings to the OS
            osManager.ApplyNetworkConfig(p);
            return null;
        }
        public SigCoreMessage HandleGetNetworkConfig(JObject payload, ulong msgId, ISession session) {
            NetworkSettingsPayload settings = hardwareManager.GetNetworkConfig();
            SigCoreMessage msg = SigCoreMessage.CreateNetworkConfig(msgId, settings.ToJson());
            return msg;
        }


        public SigCoreMessage HandleGetRelayConfig(JObject payload, ulong msgId, ISession session) {
            uint channel = payload.Value<uint>("channel");
            RelayConfigPayload configPayload = hardwareManager.GetRelayConfig(channel);
            return SigCoreMessage.CreateRelayConfig(msgId, configPayload);

        }
        public SigCoreMessage HandleSetRelayConfig(JObject payload, ulong msgId, ISession session) {
            RelayConfigPayload config = new RelayConfigPayload(payload);
            hardwareManager.SetRelayConfig(config); // how does this become null???
            return null;
        }

        public SigCoreMessage HandleGetDInConfig(JObject payload, ulong msgId, ISession session) {
            uint channel = payload.Value<uint>("channel");
            DInConfigPayload configPayload = hardwareManager.GetDInConfig(channel);
            return SigCoreMessage.CreateDInConfig(msgId, configPayload);
        }

        public SigCoreMessage HandleSetDInConfig(JObject payload, ulong msgId, ISession session) {
            DInConfigPayload dInConfigPayload = new DInConfigPayload(payload);
            hardwareManager.SetDInConfig(dInConfigPayload); // how does this become null???
            return null;
        }


        public SigCoreMessage HandleGetRelay(JObject payload, ulong msgId, ISession session) {
            uint channel = payload.Value<uint>("channel");
            bool val = hardwareManager.GetRelayOutput(channel);
            return SigCoreMessage.CreateRelay(msgId, channel, val);
        }

        public SigCoreMessage HandleGetPIDConfig(JObject payload, ulong msgId, ISession session) {
            uint channel = payload.Value<uint>("channel");
            JObject configPayload = hardwareManager.GetPIDConfig(channel);
            return SigCoreMessage.CreatePIDConfig(msgId, channel, configPayload);
        }

        public SigCoreMessage HandleSetPIDConfig(JObject payload, ulong msgId, ISession session) {
            hardwareManager.SetPIDConfig(payload);
            return null;
        }

        public SigCoreMessage HandleGetPIDCurVal(JObject payload, ulong msgId, ISession session) {
            uint channel = payload.Value<uint>("channel");
            JObject curValPayload = hardwareManager.GetPIDCurVal(channel, true);
            return SigCoreMessage.CreatePIDCurVal(msgId, channel, curValPayload);
        }

        public SigCoreMessage HandleSetPIDCurVal(JObject payload, ulong msgId, ISession session) {
            hardwareManager.SetPIDCurVal(payload);
            return null;
        }


        public SigCoreMessage HandleSubscribe(JObject payload, ulong msgId, ISession session) {
            var delivery = new SubscriptionDelivery(session, () => {
                if (session is ClientSession client)
                    client.Close();
                else
                    RemoveSubscriber(session);
            });
            bool added = _subscribers.TryAdd(session, delivery);
            if (added) {
                if (session is ClientSession clientSession)
                    clientSession.MarkSubscribed();
                try {
                    // Read actual channel values for this subscriber. Preserve
                    // the global change-only notification state for all others.
                    var snapshot = SubscriptionSnapshot.Capture(
                        hardwareManager.GetDIn,
                        hardwareManager.GetAnalogIn,
                        hardwareManager.GetRelayOutput,
                        hardwareManager.GetAOutValue,
                        ch => hardwareManager.GetPIDCurVal(ch, true),
                        hardwareManager.GetLoggerStatus,
                        hardwareManager.IsLoggingEnabled);
                    if (!delivery.SendInitialAsync(snapshot).GetAwaiter().GetResult()) {
                        RemoveSubscriber(session);
                        return null;
                    }
                } catch {
                    RemoveSubscriber(session);
                    if (session is ClientSession client)
                        client.Close();
                    throw;
                }
            }

            _log.Info(
                "Subscription",
                added ? "Subscribed" : "SubscribeRepeated",
                $"Session {session.SessionID} subscribed to server notifications.");

            return null;
        }

        public void RemoveSubscriber(ISession session) {
            if (session == null)
                return;

            if (_subscribers.TryRemove(session, out SubscriptionDelivery delivery)) {
                delivery.Cancel();
                if (session is ClientSession clientSession)
                    clientSession.MarkUnsubscribed();
                _log.Info(
                    "Subscription",
                    "SubscriberRemoved",
                    $"Session {session.SessionID} removed from subscriber list.");
            }
        }
        public SigCoreMessage HandleGetFRAM(JObject payload, ulong msgId, ISession session) {
            JObject fram = hardwareManager.BuildConfigPayload();
            return SigCoreMessage.CreateFRAM(msgId, fram);
        }
        public SigCoreMessage HandleGetLoggingConfig(JObject payload, ulong msgId, ISession session) {
            JObject config = hardwareManager.GetLoggerConfig();
            return SigCoreMessage.CreateLoggimgConfig(msgId, config);
        }

        public SigCoreMessage HandleSetLoggingConfig(JObject payload, ulong msgId, ISession session) {
            hardwareManager.SetLoggerConfig(payload);
            return null;
        }
        public SigCoreMessage HandleGetLoggingStatus(JObject payload, ulong msgId, ISession session) {
            string status = hardwareManager.GetLoggerStatus();
            bool logging = hardwareManager.IsLoggingEnabled();
            return SigCoreMessage.CreateLoggingStatus(status, logging);
        }
        public SigCoreMessage HandleRestart(JObject payload, ulong msgId, ISession session) {
            osManager.RestartDevice();
            return null;
        }

        public SigCoreMessage HandleShutdown(JObject payload, ulong msgId, ISession session) {
            osManager.ShutdownDevice();
            return null;
        }
        public SigCoreMessage HandleGetStatus(JObject payload, ulong msgId, ISession session) {
            JObject status = new JObject();

            status["sections"] = new JArray();

            hardwareManager.GetSystemStatus(status);
            osManager.GetSystemStatus(status);
            hardwareManager.GetWiFiStatus(status);

            // Machine-readable update configuration. Existing status consumers
            // can ignore this additive field.
            status["update"] = hardwareManager.GetUpdateConfig();

            return SigCoreMessage.CreateStatus(status, msgId);
        }


        public SigCoreMessage HandleStatus(JObject payload, ulong msgId, ISession session) => null;
        public SigCoreMessage HandleAnalogInValue(JObject payload, ulong msgID, ISession session) => null;
        public SigCoreMessage HandleAInConfig(JObject payload, ulong msgID, ISession session) => null;
        public SigCoreMessage HandleDIn(JObject payload, ulong msgID, ISession session) => null;
        public SigCoreMessage HandleAOut(JObject payload, ulong msgID, ISession session) => null;
        public SigCoreMessage HandleAOutConfig(JObject payload, ulong msgID, ISession session) => null;
        public SigCoreMessage HandleGlobalConfig(JObject payload, ulong msgId, ISession session) => null;
        public SigCoreMessage HandleRelayConfig(JObject payload, ulong msgId, ISession session) => null;
        public SigCoreMessage HandleDInConfig(JObject payload, ulong msgId, ISession session) => null;
        public SigCoreMessage HandleRelay(JObject payload, ulong msgId, ISession session) => null;
        public SigCoreMessage HandlePIDConfig(JObject payload, ulong msgId, ISession session) => null;
        public SigCoreMessage HandlePIDCurVal(JObject payload, ulong msgId, ISession session) => null;
        public SigCoreMessage HandleLoggingStatus(JObject payload, ulong msgId, ISession session) => null;
        public SigCoreMessage HandleDInChangeAlert(JObject payload, ulong msgId, ISession session) => null;
        public SigCoreMessage HandleAInChangeAlert(JObject payload, ulong msgId, ISession session) => null;
        public SigCoreMessage HandleRelayChangeAlert(JObject payload, ulong msgId, ISession session) => null;
        public SigCoreMessage HandleAOutChangeAlert(JObject payload, ulong msgId, ISession session) => null;
        public SigCoreMessage HandlePIDCurValChangeAlert(JObject payload, ulong msgId, ISession session) => null;
        public SigCoreMessage HandleFRAM(JObject payload, ulong msgId, ISession session) => null;
        public SigCoreMessage HandleLoggingConfig(JObject payload, ulong msgId, ISession session) => null;
        public SigCoreMessage HandleNetworkConfig(JObject payload, ulong msgId, ISession session) => null;
        public SigCoreMessage HandleConnectResult(JObject payload, ulong msgId, ISession session) => null;


        public async Task NotifyDInChanged(bool[] vals) {
            SigCoreMessage msg = SigCoreMessage.CreateDInChangeAlert(vals);
            await Broadcast(msg);
        }

        public async Task NotifyAInChanged(double[] vals) {
            SigCoreMessage msg = SigCoreMessage.CreateAInChangeAlert(vals);
            await Broadcast(msg);
        }

        public async Task NotifyRelayChange(uint channel, bool val) {
            SigCoreMessage msg = SigCoreMessage.CreateRelayChangeAlert(channel, val);
            await Broadcast(msg);
        }

        public async Task NotifyAOutChanged(uint channel, double val, bool auto) {
            SigCoreMessage msg = SigCoreMessage.CreateAOutChangeAlert(channel, val, auto);
            await Broadcast(msg);
        }

        public async Task NotifyPIDChanged(uint channel, JObject vals) {
            SigCoreMessage msg = SigCoreMessage.CreatePIDCurValChangeAlert(channel, vals);
            await Broadcast(msg);
        }
        public async Task NotifyLoggerChanged(string status, bool logging) {
            SigCoreMessage msg = SigCoreMessage.CreateLoggingStatus(status, logging);
            await Broadcast(msg);
        }

        public SigCoreMessage HandleResetPID(JObject payload, ulong msgId, ISession session) {
            uint channel = payload.Value<uint>("channel");
            hardwareManager.ResetPID(channel);
            return null;
        }

        public async Task Broadcast(SigCoreMessage msg) {
            foreach (var kvp in _subscribers) {
                ISession session = kvp.Key;
                if (session.IsConnected)
                    await kvp.Value.PublishAsync(msg);
            }
        }

        public SigCoreMessage HandleFactoryReset(JObject payloadObj, ulong msgId, ISession session) {
            try {
                if (payloadObj == null) {
                    return SigCoreMessage.CreateFactoryResetResult(
                        msgId,
                        false,
                        "Factory Settings payload is missing.");
                }

                string serial = (string)payloadObj["serial"] ?? "";
                string systemName = (string)payloadObj["systemName"] ?? "";
                string revision = (string)payloadObj["revision"] ?? "";
                string version = (string)payloadObj["version"] ?? "";
                string hostname = (string)payloadObj["hostname"] ?? "";
                string manifestURL = (string)payloadObj["manifest_url"] ?? "";
                string manifestSigUrl = (string)payloadObj["manifest_sig_url"] ?? "";
                string URL = (string)payloadObj["url"] ?? "";
                string sigUrl = (string)payloadObj["signature"] ?? "";

                if (string.IsNullOrWhiteSpace(serial) ||
                    string.IsNullOrWhiteSpace(revision) ||
                    string.IsNullOrWhiteSpace(version) ||
                    string.IsNullOrWhiteSpace(hostname) ||
                    string.IsNullOrWhiteSpace(systemName)) {

                    return SigCoreMessage.CreateFactoryResetResult(
                        msgId,
                        false,
                        "Serial, revision, version, hostname, and system name are required.");
                }

                hardwareManager.FactoryReset(
                    serial,
                    systemName,
                    version,
                    revision,
                    manifestURL,
                    manifestSigUrl,
                    URL,
                    sigUrl,
                    hostname);

                OsManager.CommandResult osResult = osManager.FactoryReset(hostname);

                JObject verification = hardwareManager.VerifyFactoryReset(
                    serial,
                    systemName,
                    version,
                    revision,
                    manifestURL,
                    manifestSigUrl,
                    URL,
                    sigUrl,
                    hostname);

                bool hardwareVerified = verification.Value<bool>("success");
                bool osVerified = osResult.ExitCode == 0;

                JObject details = new JObject {
                    ["configurationVerified"] = hardwareVerified,
                    ["osHostnameVerified"] = osVerified,
                    ["osExitCode"] = osResult.ExitCode,
                    ["verification"] = verification
                };

                if (!osVerified) {
                    details["osError"] = osResult.StdErr ?? "";
                    return SigCoreMessage.CreateFactoryResetResult(
                        msgId,
                        false,
                        "Factory configuration was written, but the OS hostname update failed.",
                        details);
                }

                if (!hardwareVerified) {
                    return SigCoreMessage.CreateFactoryResetResult(
                        msgId,
                        false,
                        "Factory Settings verification failed.",
                        details);
                }

                return SigCoreMessage.CreateFactoryResetResult(
                    msgId,
                    true,
                    "Factory Settings applied and verified.",
                    details);

            } catch (Exception ex) {
                _log.Error("FactorySettings", "FactoryResetFailed", "Factory Settings failed.", ex);
                return SigCoreMessage.CreateFactoryResetResult(
                    msgId,
                    false,
                    "Factory Settings failed: " + ex.Message);
            }
        }

    }
}
