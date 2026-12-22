using Newtonsoft.Json.Linq;
using System;
using System.IO;

namespace SigCoreCommon.Update {
    public enum UpdateVersionRelation {
        Invalid, Older, Current, NewMajor, NewerCompatible
    }

    public static class UpdateRuntimeStatus {
        // /run is volatile on the target; periodic checks never write to SD storage.
        public const string Path = "/run/sigcore-update-status.json";
        public static readonly TimeSpan MaximumAge = TimeSpan.FromMinutes(18);

        public static UpdateVersionRelation Compare(string installed, string published) {
            if (!Version.TryParse(installed, out var current) ||
                !Version.TryParse(published, out var target) ||
                current.Build < 0 || target.Build < 0 ||
                current.Revision >= 0 || target.Revision >= 0)
                return UpdateVersionRelation.Invalid;
            int order = target.CompareTo(current);
            if (order < 0) return UpdateVersionRelation.Older;
            if (order == 0) return UpdateVersionRelation.Current;
            return target.Major != current.Major
                ? UpdateVersionRelation.NewMajor : UpdateVersionRelation.NewerCompatible;
        }

        public static void Publish(string installed, string revision, string status,
            string available, string path = Path) {
            JObject data = new JObject {
                ["installedVersion"] = installed,
                ["revision"] = revision,
                ["status"] = status,
                ["availableVersion"] = available,
                ["updatedUnixSeconds"] = DateTimeOffset.UtcNow.ToUnixTimeSeconds()
            };
            string temp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try {
                File.WriteAllText(temp, data.ToString(Newtonsoft.Json.Formatting.None));
                File.Move(temp, path, true);
            } finally {
                if (File.Exists(temp)) File.Delete(temp);
            }
        }

        // Refuse stale data and data from a different installed release or revision.
        public static JObject? Read(string installed, string revision, string path = Path) {
            if (string.IsNullOrWhiteSpace(installed) || string.IsNullOrWhiteSpace(revision))
                return null;
            try {
                JObject data = JObject.Parse(File.ReadAllText(path));
                if (data.Value<string>("installedVersion") != installed ||
                    !string.Equals(data.Value<string>("revision"), revision, StringComparison.OrdinalIgnoreCase))
                    return null;
                long age = DateTimeOffset.UtcNow.ToUnixTimeSeconds() -
                    data.Value<long>("updatedUnixSeconds");
                if (age < 0 || age > MaximumAge.TotalSeconds ||
                    string.IsNullOrWhiteSpace(data.Value<string>("status")) ||
                    string.IsNullOrWhiteSpace(data.Value<string>("availableVersion")))
                    return null;
                return data;
            } catch {
                // A missing, unreadable, or invalid file must not break Core status.
                return null;
            }
        }
    }
}
