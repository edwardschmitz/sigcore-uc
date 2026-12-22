using Newtonsoft.Json.Linq;
using System;

namespace SigCoreCommon.Payloads {

    public class AInConfigPayload : JObjectBacked {

        public AInConfigPayload(JObject root) : base(root) { }
        public AInConfigPayload() : base() { }

        // ─────────────────────────
        // Static enum domains (INT)
        // ─────────────────────────

        public static (string Name, int Value)[] CalTypes {
            get {
                Array values = Enum.GetValues(typeof(AnalogInputCalibrationType));
                (string, int)[] result = new (string, int)[values.Length];

                for (int i = 0; i < values.Length; i++) {
                    AnalogInputCalibrationType ct = (AnalogInputCalibrationType)values.GetValue(i);
                    result[i] = (ct.ToString(), (int)ct);
                }

                return result;
            }
        }
        public static (string Name, int Value)[] Ranges {
            get {
                Array values = Enum.GetValues(typeof(AnalogInputRange));
                (string, int)[] result = new (string, int)[values.Length];

                for (int i = 0; i < values.Length; i++) {
                    AnalogInputRange r = (AnalogInputRange)values.GetValue(i);
                    result[i] = (r.ToString(), (int)r);
                }

                return result;
            }
        }
        public static (string Name, int Value)[] DisplayFormats {
            get {
                Array values = Enum.GetValues(typeof(AnalogDisplayFormat));
                (string, int)[] result = new (string, int)[values.Length];

                for (int i = 0; i < values.Length; i++) {
                    AnalogDisplayFormat d = (AnalogDisplayFormat)values.GetValue(i);
                    result[i] = (d.ToString(), (int)d);
                }

                return result;
            }
        }

        // ─────────────────────────
        // Core properties
        // ─────────────────────────

        public uint Channel {
            get => Get<uint>("channel", 0);
            set => Set("channel", value);
        }

        public string Name {
            get => Get<string>("name", string.Empty);
            set => Set("name", value);
        }

        public string Units {
            get => Get<string>("units", string.Empty);
            set => Set("units", value);
        }

        public int AveragingSamples {
            get => Get<int>("avgSamples", 1);
            set => Set("avgSamples", value);
        }

        public int Precision {
            get => Get<int>("precision", 3);
            set => Set("precision", value);
        }

        // ─────────────────────────
        // Enum-backed fields (INT, legacy-safe)
        // ─────────────────────────

        public int CalibrationType {
            get {
                JToken token = _root["calType"];
                if (token == null || token.Type != JTokenType.Integer)
                    return (int)AnalogInputCalibrationType.mXplusB;

                return token.ToObject<int>();
            }
            set => Set("calType", value);
        }

        public int InputRange {
            get {
                JToken token = _root["range"];
                if (token == null || token.Type != JTokenType.Integer)
                    return (int)AnalogInputRange.Voltage5V;

                return token.ToObject<int>();
            }
            set => Set("range", value);
        }

        public int Display {
            get {
                JToken token = _root["display"];
                if (token == null || token.Type != JTokenType.Integer)
                    return (int)AnalogDisplayFormat.FixedPoint;

                return token.ToObject<int>();
            }
            set => Set("display", value);
        }

        // ─────────────────────────
        // mX + B calibration
        // ─────────────────────────

        public double M {
            get => Get<double>("m", 1.0);
            set => Set("m", value);
        }

        public double B {
            get => Get<double>("b", 0.0);
            set => Set("b", value);
        }

        // ─────────────────────────
        // Polynomial calibration (string-based)
        // ─────────────────────────

        public string PolynomialCoefficientsString {
            get => Get<string>("polyString", string.Empty);
            set => Set("polyString", value);
        }

        // ─────────────────────────
        // MultiPoint calibration (string-based)
        // ─────────────────────────

        public string PiecewisePairsString {
            get => Get<string>("pieceWiseString", string.Empty);
            set => Set("pieceWiseString", value);
        }
    }
}
