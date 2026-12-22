using Newtonsoft.Json.Linq;
using SigCoreCommon.Payloads;
using System;

namespace SigCoreCommon {
    public class MYSQL_LOGGER {
        public DataLoggerConfig Config { get; }

        public MYSQL_LOGGER(HardwareManager owner) {
            _ = owner;
            this.Config = new DataLoggerConfig();
            this.Config.Status = "Data logging moved to Automation Settings";
        }

        // Legacy configuration payload only. The Core no longer writes process data.
        internal JObject GetConfig() {
            return Config.ToPayload();
        }

        internal void SetConfig(JObject payload) {
            Config.FromPayload(payload);
            Config.Enabled = false;
            Config.Status = "Data logging moved to Automation Settings";
        }

        internal string GetStatus() {
            return Config.Status;
        }
        public bool IsLogging() { return Config.Enabled; }

        public class DataLoggerConfig {
            public bool Enabled { get; set; } = false;
            public double IntervalSec { get; set; } = 1.0;
            public string Server { get; set; } = "192.168.0.125";
            public int Port { get; set; } = 3306;
            public string Database { get; set; } = "sigcore_data_logger";
            public string User { get; set; } = "edward";
            public string Password { get; set; } = "";
            public string TableName { get; set; } = "data_log";
            public string SchemaVersion { get; set; } = "1.0";
            public int ConnectionTimeoutSec { get; set; } = 5;
            public int CommandTimeoutSec { get; set; } = 10;
            public string Status { get; set; } = "Idle";

            public JObject ToPayload() {
                LoggerConfigPayload payload = new LoggerConfigPayload();

                payload.Enabled = Enabled;
                payload.IntervalSec = IntervalSec;
                payload.Server = Server;
                payload.Port = Port;
                payload.Database = Database;
                payload.User = User;
                payload.Password = Password;
                payload.TableName = TableName;
                payload.SchemaVersion = SchemaVersion;
                payload.ConnectionTimeoutSec = ConnectionTimeoutSec;
                payload.CommandTimeoutSec = CommandTimeoutSec;
                payload.Status = Status;

                return payload.ToJson();
            }

            public void FromPayload(JObject obj) {
                if (obj == null)
                    return;

                LoggerConfigPayload payload = new LoggerConfigPayload(obj);

                Enabled = payload.Enabled;
                IntervalSec = payload.IntervalSec;
                Server = payload.Server;
                Port = payload.Port;
                Database = payload.Database;
                User = payload.User;
                Password = payload.Password;
                TableName = payload.TableName;
                SchemaVersion = payload.SchemaVersion;
                ConnectionTimeoutSec = payload.ConnectionTimeoutSec;
                CommandTimeoutSec = payload.CommandTimeoutSec;
                Status = payload.Status;
            }
        }
    }
}
