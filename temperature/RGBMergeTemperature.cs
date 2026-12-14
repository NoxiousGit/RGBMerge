using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.Threading;
using LibreHardwareMonitor.Hardware;

// stdout is a private JSON-lines pipe to RGBMerge. No web server, WMI or GUI.
internal static class RGBMergeTemperature {
    static string Quote(string s) {
        return "\"" + (s ?? "").Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\r", " ").Replace("\n", " ") + "\"";
    }
    static void Collect(IHardware h, List<string> result) {
        h.Update();
        if (h.HardwareType == HardwareType.Cpu) {
            foreach (ISensor s in h.Sensors) {
                if (s.SensorType != SensorType.Temperature || !s.Value.HasValue) continue;
                float value = s.Value.Value;
                if (float.IsNaN(value) || float.IsInfinity(value)) continue;
                result.Add("{\"hardware_type\":\"Cpu\",\"sensor_type\":\"Temperature\",\"name\":" + Quote(s.Name)
                    + ",\"identifier\":" + Quote(s.Identifier.ToString()) + ",\"value\":"
                    + value.ToString(CultureInfo.InvariantCulture) + "}");
            }
        }
        foreach (IHardware sub in h.SubHardware) Collect(sub, result);
    }
    static int Main(string[] args) {
        // Optional bounded diagnostic; ordinary execution only writes to stdout.
        int samples = 0;
        if (args.Length == 2) {
            Console.SetOut(new System.IO.StreamWriter(args[0], false, new System.Text.UTF8Encoding(false)) { AutoFlush = true });
            samples = int.Parse(args[1], CultureInfo.InvariantCulture);
        }
        Computer computer = null;
        Stopwatch clock = Stopwatch.StartNew();
        long nextDetect = 0;
        try {
            while (true) {
                var sensors = new List<string>();
                string error = "";
                try {
                    if (computer == null) {
                        computer = new Computer { IsCpuEnabled = true };
                        computer.Open();
                    }
                    foreach (IHardware h in computer.Hardware) Collect(h, sensors);
                    // Zero is not a real Ryzen CPU temperature. The Python side
                    // rejects it; it commonly indicates missing PawnIO access.
                    if ((sensors.Count == 0 || sensors.TrueForAll(s => s.EndsWith(":0}"))) && clock.ElapsedMilliseconds >= nextDetect) {
                        computer.Close(); computer = null;
                        nextDetect = clock.ElapsedMilliseconds + 10000;
                        error = "CPU sensor unavailable; check LibreHardwareMonitor driver/permissions";
                    }
                } catch (Exception ex) {
                    error = ex.GetType().Name + ": " + ex.Message;
                    if (computer != null) { try { computer.Close(); } catch {} computer = null; }
                }
                Console.WriteLine("{\"sensors\":[" + string.Join(",", sensors) + "],\"error\":" + Quote(error) + "}");
                Console.Out.Flush();
                if (samples > 0 && --samples == 0) return 0;
                Thread.Sleep(1000);
            }
        } catch (System.IO.IOException) { return 0; }
        finally { if (computer != null) computer.Close(); }
    }
}
