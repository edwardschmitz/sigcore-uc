#nullable enable
namespace SigCoreCommon;

// Explicit protocol values: never reorder or reuse these values.
public enum AnalogInputCalibrationType { None = 0, mXplusB = 1, MultiPoint = 2, Polynomial = 3, Log10 = 4 }
public enum AnalogInputRange { Voltage256mV = 0, Voltage1024mV = 1, Voltage2048mV = 2, Voltage5V = 3, Voltage10V = 4, Current = 5, GNDSense = 6 }
public enum AnalogDisplayFormat { FixedPoint = 0, Scientific = 1 }
public enum AnalogOutputMode { Voltage = 0, PWM = 1 }
public enum SamplesPerSecond { Low = 0, Medium = 1, High = 2 }
