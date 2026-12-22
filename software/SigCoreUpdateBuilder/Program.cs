using System;
using System.IO;
using System.Text.Json;
using SigCoreCommon.Update;

namespace SigCoreUpdateBuilder {
    class Program {
        static int Main(string[] args) {
            // Major package signing reuses the same local signing implementation as
            // the normal SCU builder. Verification remains separate in the installer.
            if (args.Length > 0 && args[0] == "--sign-major-manifest")
                return SignMajorManifest(args);
            if (args.Length < 4) {
                Console.WriteLine("Usage:");
                Console.WriteLine("  builder.exe <revision> <version> <notes> <private_key.pem>");
                return 0;
            }

            string revision = args[0];
            string version = args[1];
            string notes = args[2];
            string privKey = args[3];

            UpdateBuilder builder = new UpdateBuilder(revision, version, notes, privKey);
            builder.Run();
            return 0;
        }

        private static int SignMajorManifest(string[] args) {
            if (args.Length != 3) {
                Console.Error.WriteLine("Usage: --sign-major-manifest <installer-manifest.json> <private_key.pem>");
                return 2;
            }
            try {
                string manifest = Path.GetFullPath(args[1]);
                if (!string.Equals(Path.GetFileName(manifest), "installer-manifest.json", StringComparison.Ordinal))
                    throw new InvalidDataException("Expected installer-manifest.json.");
                if (new FileInfo(manifest).Length > 64 * 1024)
                    throw new InvalidDataException("Major manifest exceeds size limit.");
                using (JsonDocument document = JsonDocument.Parse(File.ReadAllBytes(manifest))) {
                    if (document.RootElement.ValueKind != JsonValueKind.Object ||
                        !document.RootElement.TryGetProperty("format", out JsonElement format) ||
                        format.ValueKind != JsonValueKind.String ||
                        format.GetString() != "sigcore-major-update-v1")
                        throw new InvalidDataException("Unsupported major manifest format.");
                }
                string signature = Path.ChangeExtension(manifest, ".sig");
                if (File.Exists(signature))
                    throw new IOException("Signature already exists.");
                SignatureHelper.SignFile(args[2], manifest, signature);
                Console.WriteLine("Signed major installation manifest.");
                return 0;
            } catch (Exception ex) {
                Console.Error.WriteLine($"Major manifest signing failed: {ex.GetType().Name}.");
                return 1;
            }
        }
    }
}
